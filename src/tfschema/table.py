"""Rows as aligned columns, for a person rather than a program.

``--format tsv`` and ``--format table`` are the same rows at the same level of
detail, rendered for two different readers: tabs for ``awk``, padded columns for
eyes. Neither re-derives anything, and both show a value through
:func:`tfschema.rows.clean`, so they cannot disagree about what changed.

Three decisions make a wide dataset readable, and none of them costs a reader
anything:

* The columns that identify the comparison — lens, provider, both versions — are the
  same for every row in a block, so they go in the heading above it rather than
  repeating down the page.
* ``target`` is dropped. It is declared with the change itself, so ``attribute``
  next to ``attribute_removed`` tells a reader nothing.
* ``before`` and ``after`` become one column, which is how the change actually
  reads: ``string → set(string)``.

Names are never abbreviated. An object name or an attribute path is the thing a
reader copies into the next command, or greps a module for, and a name with its
middle missing is no longer that thing. So the table is as wide as the widest name
in it — measured on azurerm 3.117.1 against 4.0.0, 190 characters, where one
66-character object name sets the width of all 534 lines. Narrowing the question with
``--object`` is what keeps it readable; ``less --chop-long-lines`` is what reads the
whole of it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence

from tfschema.color import Palette
from tfschema.rows import Row, change_named, clean, order

#: The columns a person reads, named as :mod:`tfschema.rows` names them. ``detail``
#: holds what a tab-separated line keeps in ``before`` and ``after``, and ``target``
#: is left out because the change name already says whether an attribute, a block or
#: an object moved.
HEADINGS = ("kind", "name", "path", "change", "detail")

#: Between a value and the next column: enough to separate, not enough to look sparse.
GAP = "  "

_ARROW = " → "


def render(rows: Iterable[Row], colors: Palette) -> str:
    """The rows as aligned columns under a heading row. No rows renders as nothing."""
    ordered = order(rows)
    if not ordered:
        return ""

    cells = [_cells(row) for row in ordered]
    widths = _widths([HEADINGS, *cells])

    # A label and not dim: column names are what a reader finds a value by, and dim
    # is the one code in this palette a terminal is liable to render near-invisible.
    heading = _line(HEADINGS, widths, [colors.label] * len(HEADINGS))
    body = (_line(row, widths, _painters(row, colors)) for row in cells)
    return "".join(f"{line}\n" for line in [heading, *body])


def _cells(row: Row) -> tuple[str, ...]:
    """One row's columns. Names are shown whole; only a value is bounded."""
    return (
        row.kind,
        row.name,
        row.path,
        row.change,
        _detail(row),
    )


def _detail(row: Row) -> str:
    """The two values as one reading: what it was, and what it is now.

    Either side can be absent — an attribute that gained a deprecation message had
    none before — and the arrow is kept in that case, because which side is missing
    is the fact being reported.
    """
    before, after = clean(row.before), clean(row.after)
    if not before and not after:
        return ""
    return f"{before}{_ARROW}{after}".strip()


def _widths(rows: Sequence[Sequence[str]]) -> tuple[int, ...]:
    return tuple(max(len(row[column]) for row in rows) for column in range(len(HEADINGS)))


def _painters(cells: Sequence[str], colors: Palette) -> list[Callable[[str], str]]:
    """How each column of one row is marked up.

    Only the change is colored, the way its status reads in a patch: a reader scans
    that column for the removals, and coloring the names beside it would turn every
    line into a block of one color and defeat the scan.
    """
    return [_plain, _plain, _plain, _change(cells[HEADINGS.index("change")], colors), _plain]


def _change(change: str, colors: Palette) -> Callable[[str], str]:
    """The palette role for one change, read off the vocabulary rather than its name.

    The direction a change went is declared with the change in :mod:`tfschema.rows`,
    and it names the palette role, so this is a lookup rather than a guess at what an
    ``_added`` suffix was meant to imply.
    """
    paint: Callable[[str], str] = getattr(colors, change_named(change).direction)
    return paint


def _plain(text: str) -> str:
    return text


def _line(
    cells: Sequence[str], widths: Sequence[int], painters: Sequence[Callable[[str], str]]
) -> str:
    """One line: each value colored, each pad left plain, and no trailing blanks.

    Coloring the text and padding around it, rather than coloring a padded cell,
    keeps the escapes off the whitespace — an escape pair around six spaces is
    invisible on screen and survives into any file somebody later reads. The last
    column is never padded, so a line ends at the last thing written.
    """
    last = len(cells) - 1
    pieces = []
    for index, (value, paint) in enumerate(zip(cells, painters, strict=True)):
        padding = "" if index == last else " " * (widths[index] - len(value))
        pieces.append(paint(value) + padding)
    return GAP.join(pieces).rstrip()
