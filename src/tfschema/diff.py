"""Comparing two materialized sides, along either axis.

Along the **provider axis** the lens is held fixed and the version moves: what did
this release change. Across the **Terraform axis** the version is held fixed and the
lens moves: what does a newer Terraform expose that an older one cannot see. Both are
the same operation on two generated documents, which is why there is one comparison
here rather than two.

Nothing is read from git and nothing is written. A comparison is a pure function of
two documents, so the whole of it is testable against real provider releases with no
repository, no network and no Terraform.

Three levels of detail, because three different questions get asked:

* **objects** — which resources changed, derived by grouping the rows. This is the
  answer that was impossible before the document was decomposed: 29 of 3,346 files
  for an AWS release.
* **rows** — what changed, in the closed vocabulary of :mod:`tfschema.rows`, which is
  what a policy question is written against. Rendered two ways, from the same rows:
  tab separated for ``awk``, and as aligned columns by :mod:`tfschema.table` for a
  person.
* **patch** — the exact text, rendered with :mod:`difflib` over the same deterministic
  bytes an export would write. Deliberately not ``git diff``: this tool needs no git
  at runtime, and the container therefore does not ship it.
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath

from tfschema.changes import compare as compare_documents
from tfschema.errors import TfschemaError
from tfschema.materialize import Material
from tfschema.rows import KINDS, Context, Direction, Row, Target, change_named
from tfschema.split import decompose, encode


class DiffError(TfschemaError, ValueError):
    """A comparison was asked for that cannot be answered."""


class Status(StrEnum):
    """What happened to one object, and everything that follows from it.

    The letters are git's, so that the output is familiar even though nothing here
    consults git, and they are the serialized form: a status renders as ``A`` wherever
    one is written out. The verb is how a tally reads it, the symbol how a summary
    line marks it, and the direction names the palette role that paints it — as data,
    so that nothing in this layer imports :mod:`tfschema.color`. Four facts that had
    to agree across four modules, declared once.

    The order of declaration is the order a tally lists them: added, changed, removed.
    """

    verb: str
    symbol: str
    direction: Direction

    def __new__(cls, letter: str, verb: str, symbol: str, direction: Direction) -> Status:
        status = str.__new__(cls, letter)
        status._value_ = letter
        status.verb = verb
        status.symbol = symbol
        status.direction = direction
        return status

    ADDED = ("A", "added", "+", Direction.ADDED)
    CHANGED = ("M", "changed", "~", Direction.CHANGED)
    REMOVED = ("D", "removed", "-", Direction.REMOVED)

    @classmethod
    def traveling(cls, direction: Direction) -> Status:
        """The status for one direction of travel, which is how a row reports it."""
        for status in cls:
            if status.direction is direction:
                return status
        raise DiffError(f"no object status travels {direction!r}")


@dataclass(frozen=True)
class ObjectChange:
    """One schema object that differs, and in which direction."""

    section: str
    name: str
    status: Status

    @property
    def kind(self) -> str:
        """What the object is, named the way every row and every other format names it.

        Derived from the section rather than carried separately, exactly as
        :attr:`tfschema.rows.Row.kind` is, so a summary and a table cannot disagree
        about what they are both looking at.
        """
        return KINDS.get(self.section, self.section)

    @property
    def path(self) -> PurePosixPath:
        """Where this object lives in an exported tree."""
        return PurePosixPath(self.section) / f"{self.name}.json"


@dataclass(frozen=True)
class Comparison:
    """What differs between two materialized sides."""

    #: The side a comparison reads from, which every format names ``from``.
    left: Material
    #: The side it reads to, named ``to`` wherever one is written out.
    right: Material
    rows: tuple[Row, ...]

    @property
    def is_empty(self) -> bool:
        return not self.rows

    def objects(self) -> tuple[ObjectChange, ...]:
        """Which objects differ, derived from the rows rather than counted separately.

        Deriving it is what stops the headline and the detail disagreeing. An object
        is added or removed only if a row says so; anything else that produced a row
        is a change to an object both sides have.
        """
        statuses: dict[tuple[str, str], Status] = {}
        for row in self.rows:
            key = (row.section, row.name)
            change = change_named(row.change)
            if change.target is Target.OBJECT and change.direction is not Direction.CHANGED:
                statuses[key] = Status.traveling(change.direction)
            else:
                statuses.setdefault(key, Status.CHANGED)
        return tuple(
            ObjectChange(section=section, name=name, status=statuses[(section, name)])
            for section, name in sorted(statuses)
        )

    def by_kind(self) -> dict[str, list[ObjectChange]]:
        """Grouped by what the objects are: resources together, data sources together.

        By kind rather than by the document section they were found in, because the
        kind is the word a reader thinks in and the word the table, the tab-separated
        rows and the JSON document all use for the same objects. The section names
        the shape of Terraform's document, and belongs to the layout of an export.
        """
        grouped: dict[str, list[ObjectChange]] = {}
        for change in self.objects():
            grouped.setdefault(change.kind, []).append(change)
        return {kind: grouped[kind] for kind in sorted(grouped)}


def compare(left: Material, right: Material, *, object_name: str | None = None) -> Comparison:
    """Which changes separate two sides, optionally narrowed to one object name."""
    rows = compare_documents(left.document, right.document, _context(left, right))
    return Comparison(left=left, right=right, rows=_narrow(rows, object_name))


def patch(left: Material, right: Material, *, object_name: str | None = None) -> str:
    """The full text difference, one unified diff per object that differs."""
    before, _ = decompose(left.document, left.provenance)
    after, _ = decompose(right.document, right.provenance)

    rendered: list[str] = []
    for relative in sorted(set(before) | set(after)):
        if object_name is not None and relative.stem != _bare(object_name):
            continue
        old = encode(before[relative]).splitlines(keepends=True) if relative in before else []
        new = encode(after[relative]).splitlines(keepends=True) if relative in after else []
        if old == new:
            continue
        rendered.extend(
            difflib.unified_diff(
                old,
                new,
                fromfile=f"{left.cell.label} {left.version}/{relative}",
                tofile=f"{right.cell.label} {right.version}/{relative}",
                n=3,
            )
        )
    return "".join(rendered)


def _context(left: Material, right: Material) -> Context:
    """Label the transition the rows describe, naming both axes honestly.

    Along the provider axis one lens is responsible for every row. Across the
    Terraform axis the lens is what moved, so the column records the move rather
    than claiming one side's lens for both.
    """
    lens = left.cell.lens.label
    if left.cell.lens != right.cell.lens:
        lens = f"{left.cell.lens.label}->{right.cell.lens.label}"
    return Context(
        lens=lens,
        provider=left.cell.provider.source,
        from_version=left.version,
        to_version=right.version,
    )


def _narrow(rows: Iterable[Row], object_name: str | None) -> tuple[Row, ...]:
    """Limit to one object name, in whichever sections hold that name.

    An object name is unique only within its section, so ``azurerm_linux_web_app``
    exists as both a resource and a data source. Matching both is deliberate.
    """
    if object_name is None:
        return tuple(rows)
    wanted = _bare(object_name)
    return tuple(row for row in rows if row.name == wanted)


def _bare(object_name: str) -> str:
    """Accept the name as written, or as the file name an export gave it."""
    return object_name.removesuffix(".json")
