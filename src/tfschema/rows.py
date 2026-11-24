"""The row: one observed change, and the closed vocabulary of what can change.

A diff is reported at three levels of detail, and this is the middle one. The
headline says which objects changed; a patch says exactly how; a row says what
changed in terms a policy can be written against — that an argument became
mandatory, that a type changed, that a block's nesting mode moved.

These rows are rendered two ways from the one source: tab separated here, for a
shell, and as aligned columns in :mod:`tfschema.table`, for a person.

The vocabulary is closed, and closed is the point. It is what lets a rendered diff be
greppable, and what lets a question be expressed once and reused:

    tfschema diff aws 6.68.0 6.69.1 --format tsv | awk -F'\t' '$9=="required_set"'

``before`` and ``after`` carry a value wherever the change is about one: a type for
an attribute that arrived, changed or left, a nesting mode for a block, the item
bounds, a deprecation message. Where the verb is the whole fact — ``required_set``,
``object_removed`` — they are empty, because there is nothing a reader could act on
that the change name has not already said.

Rows are tab separated because the consumer is a shell, and every value is collapsed
to one line and bounded in length, so no single row can swamp the output: one
measured row carried 8 kilobytes of nested type expression and said nothing
actionable. The full text is always one ``--format patch`` away.

Descriptions and ``description_kind`` are deliberately not changes. They dominate the
count and change nothing about a module or a policy. See :mod:`tfschema.changes` for
the walk that produces these rows.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from tfschema.errors import TfschemaError
from tfschema.semver import Version
from tfschema.shapes import ATTRIBUTE_FLAGS, IDENTITY_FLAGS

#: The column order, which the documented one-line queries depend on: ``change`` is
#: the ninth field, so ``awk -F'\t' '$9=="required_set"'`` works as written. Adding
#: a column therefore goes on the end, never in the middle.
#:
#: The names follow Terraform's own, as far as Terraform has one. ``kind`` is this
#: tool's word for the category, because Terraform has none that spans all of them:
#: its ``mode`` covers only ``managed`` and ``data``, and a data source is explicitly
#: not a resource. ``name`` holds what Terraform calls a resource type for the five
#: resource-shaped kinds and a function name for a function, so the neutral word is
#: the honest one. ``path`` is an attribute path, which is Terraform's phrase for it,
#: and ``target`` says whether that path names an attribute, a block or the object.
COLUMNS = (
    "lens",
    "provider",
    "from_version",
    "to_version",
    "kind",
    "name",
    "path",
    "target",
    "change",
    "before",
    "after",
)

#: What each section of the schema document is called in a row. Terraform names the
#: sections after the document's shape — ``resource_schemas`` — and a reader thinks
#: in terms of what the thing is, so the row carries the kind and the section stays
#: where it belongs: the layout of an export. Spelled out rather than derived by
#: stripping a suffix, because ``functions`` does not carry one.
KINDS = {
    "provider": "provider",
    "resource_schemas": "resource",
    "data_source_schemas": "data_source",
    "functions": "function",
    "ephemeral_resource_schemas": "ephemeral_resource",
    "resource_identity_schemas": "resource_identity",
    "list_resource_schemas": "list_resource",
    "action_schemas": "action",
    "state_store_schemas": "state_store",
}


class Target(StrEnum):
    """What a change is about: the object itself, one of its blocks, or an attribute.

    The ``target`` column, as a type. It is a property of the change rather than
    something a walker passes alongside one, so it is declared with the change and
    the two cannot disagree.
    """

    OBJECT = "object"
    BLOCK = "block"
    ATTRIBUTE = "attribute"


class Direction(StrEnum):
    """Which way a change went: something arrived, something left, something moved.

    Three renderers want this fact and used to recover it from the change name's
    suffix. It is also the name of the palette role that marks a change up — as
    data, deliberately: nothing in this layer imports :mod:`tfschema.color`, and
    ``tests/test_color.py`` is what stops the two spellings drifting apart.
    """

    ADDED = "added"
    REMOVED = "removed"
    CHANGED = "changed"


@dataclass(frozen=True)
class Change:
    """One verb in the closed vocabulary, and the two facts implied by its name.

    The names carry affixes a reader relies on — ``object_added`` reads as what it
    is — but an affix is a spelling convention, not a declaration, and three modules
    were re-deriving meaning from it by matching prefixes and suffixes. Stating the
    target and the direction here makes them fields to read rather than text to parse.
    """

    name: str
    #: ``None`` where the same fact attaches at more than one target, so that the
    #: walk that saw which one records it. Deprecation is the only such fact:
    #: Terraform declares it on a whole object, on a nested block and on an
    #: attribute, with the same two fields in all three places.
    target: Target | None
    direction: Direction


#: The changes whose target the walk supplies, because the fact has more than one.
#: Named here rather than inferred, so that a reader of the vocabulary sees which
#: entries are deliberately open and why.
TARGET_FREE = frozenset({"deprecated_set", "deprecated_cleared", "deprecation_message_changed"})


def _vocabulary() -> Mapping[str, Change]:
    """Build the closed vocabulary once, as the records every reader consults."""
    entries = (
        Change("object_added", Target.OBJECT, Direction.ADDED),
        Change("object_removed", Target.OBJECT, Direction.REMOVED),
        Change("attribute_added", Target.ATTRIBUTE, Direction.ADDED),
        Change("attribute_removed", Target.ATTRIBUTE, Direction.REMOVED),
        Change("block_added", Target.BLOCK, Direction.ADDED),
        Change("block_removed", Target.BLOCK, Direction.REMOVED),
        Change("schema_version_changed", Target.OBJECT, Direction.CHANGED),
        Change("signature_changed", Target.OBJECT, Direction.CHANGED),
        Change("type_changed", Target.ATTRIBUTE, Direction.CHANGED),
        Change("deprecation_message_changed", None, Direction.CHANGED),
        Change("nesting_changed", Target.BLOCK, Direction.CHANGED),
        Change("min_items_changed", Target.BLOCK, Direction.CHANGED),
        Change("max_items_changed", Target.BLOCK, Direction.CHANGED),
        *(Change(f"{flag}_set", _flag_target(flag), Direction.CHANGED) for flag in ATTRIBUTE_FLAGS),
        *(
            Change(f"{flag}_cleared", _flag_target(flag), Direction.CHANGED)
            for flag in ATTRIBUTE_FLAGS
        ),
        *(Change(f"{flag}_set", Target.ATTRIBUTE, Direction.CHANGED) for flag in IDENTITY_FLAGS),
        *(
            Change(f"{flag}_cleared", Target.ATTRIBUTE, Direction.CHANGED)
            for flag in IDENTITY_FLAGS
        ),
    )
    return {entry.name: entry for entry in entries}


def _flag_target(flag: str) -> Target | None:
    """An attribute flag's target, unless the same flag attaches elsewhere too."""
    return None if f"{flag}_set" in TARGET_FREE else Target.ATTRIBUTE


#: The closed vocabulary, by name. Closed is the point: it is what makes the file
#: greppable, and what lets a policy question be expressed as a query once and reused.
#: A membership test reads as it always did, and everything that needs to know what a
#: change means reads the record instead of the spelling.
CHANGES: Mapping[str, Change] = _vocabulary()

#: Long enough to be actionable, short enough that no single row can bloat the file.
#: The full text is always one ``--format patch`` away.
MAX_VALUE = 200

_WHITESPACE = re.compile(r"\s+")
_HEADER = "# " + "\t".join(COLUMNS)


class RowError(TfschemaError, ValueError):
    """A row was built that the change vocabulary does not recognize."""


@dataclass(frozen=True)
class Context:
    """Which transition a batch of rows describes."""

    lens: str
    provider: str
    to_version: Version
    from_version: Version


@dataclass(frozen=True)
class Location:
    """Where a walk currently is: which object, and how deep inside its block.

    Carrying this as one value rather than four arguments is what keeps the walkers
    readable, and the dot-joined prefix is what makes a row read like an address into
    the schema: ``site_config.auto_heal_setting.trigger.status_code``.
    """

    context: Context
    section: str
    object_name: str
    prefix: str = ""

    def at(self, name: str) -> str:
        return f"{self.prefix}{name}"

    def inside(self, path: str) -> Location:
        return Location(self.context, self.section, self.object_name, f"{path}.")


@dataclass(frozen=True)
class Row:
    """One observed change."""

    lens: str
    provider: str
    from_version: Version
    to_version: Version
    section: str
    name: str
    path: str
    target: Target
    change: str
    before: str = ""
    after: str = ""

    @property
    def kind(self) -> str:
        """What the object is: a resource, a data source, a function, the provider.

        Derived from the section the walk found it in, so a row cannot disagree with
        the document it came from. A section this tooling has not seen before keeps
        its own name rather than being guessed at.
        """
        return KINDS.get(self.section, self.section)

    def to_tsv(self) -> str:
        fields = (
            self.lens,
            self.provider,
            str(self.from_version),
            str(self.to_version),
            self.kind,
            self.name,
            self.path,
            self.target,
            self.change,
            self.before,
            self.after,
        )
        return "\t".join(clean(field) for field in fields)

    @property
    def sort_key(self) -> tuple[object, ...]:
        """Canonical order, so that one comparison always renders identically.

        Lens first, because a matrix is read lens by lens and a reader wants each
        lens's answer together rather than interleaved. The versions are in the key
        even though a single comparison holds one pair of them: without that, two
        rows from different comparisons would sort equal, and the order of the
        output would fall through to set iteration order.
        """
        return (
            self.lens,
            self.to_version,
            self.section,
            self.name,
            self.path,
            self.change,
        )


def row(  # noqa: PLR0913 - four of the six are keyword-only, which is what the rule guards against
    location: Location,
    path: str,
    change: str,
    *,
    before: str = "",
    after: str = "",
    target: Target | None = None,
) -> Row:
    """Build one row, checking the change against the vocabulary as it goes.

    ``target`` is for the few changes that are the same fact at more than one target
    and so cannot name theirs: the walk saw which, and says. For every other change
    the vocabulary already knows, and a target that disagrees with it is refused
    rather than written down.
    """
    entry = change_named(change)
    target = _target(entry, target)
    context = location.context
    return Row(
        lens=context.lens,
        provider=context.provider,
        from_version=context.from_version,
        to_version=context.to_version,
        section=location.section,
        name=location.object_name,
        path=path,
        target=target,
        change=entry.name,
        before=before,
        after=after,
    )


def _target(entry: Change, named: Target | None) -> Target:
    """Which target a row records: the vocabulary's, or the walk's where it has none."""
    if entry.target is None:
        if named is None:
            raise RowError(
                f"{entry.name!r} is the same fact at more than one target, so the walk "
                "has to say which one it saw"
            )
        return named
    if named is not None and named is not entry.target:
        raise RowError(
            f"{entry.name!r} is always about {entry.target}, so it cannot record {named}"
        )
    return entry.target


def change_named(change: str) -> Change:
    """One entry of the closed vocabulary, or a refusal naming what was asked for.

    The single gate into the vocabulary: a row is built through it, and the renderers
    that need to know what a change means look it up here rather than reading the
    name's affixes back out.
    """
    entry = CHANGES.get(change)
    if entry is None:
        raise RowError(f"{change!r} is not in the change vocabulary")
    return entry


def clean(value: str) -> str:
    """One value as either rendering shows it: on one line, and bounded in length.

    Public because the aligned table shows the same values as a tab-separated line,
    and sharing the function is what stops the two from disagreeing. The bound is not
    cosmetic: one measured ``type_changed`` row carried 8 kilobytes of nested type
    expression, which belongs in a patch and not on a line.
    """
    collapsed = _WHITESPACE.sub(" ", value).strip()
    if len(collapsed) <= MAX_VALUE:
        return collapsed
    return collapsed[: MAX_VALUE - 1] + "…"


def order(rows: Iterable[Row]) -> tuple[Row, ...]:
    """Canonical order, with duplicates collapsed.

    Two lenses can observe the same change, and an object-typed attribute decomposed
    one path per field can reach the same path twice, so this is a set operation.
    """
    return tuple(sorted(set(rows), key=lambda row: row.sort_key))


def render(rows: Iterable[Row]) -> str:
    """The rows as a tab-separated document, header included."""
    body = "".join(f"{row.to_tsv()}\n" for row in order(rows))
    return f"{_HEADER}\n{body}"
