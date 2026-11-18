"""What a command writes out: a comparison three ways, and what a split wrote.

Here rather than beside :mod:`tfschema.table` and :mod:`tfschema.payload`, which are
the other two renderers, because those return a string and these print one. Printing
is the dividing line this package is built on: nothing below ``cli`` and the commands
beside it writes to a stream, so a renderer that prints belongs on this side of it.

``tfschema diff`` is the caller of the first three, which are its human formats. Its
two machine formats are a string from :mod:`tfschema.rows` or :mod:`tfschema.payload`,
printed as it stands, and need nothing from here. The last one is for ``split`` and
``export``, which write the same tree and so owe a reader the same account of it.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from tfschema.color import Palette, colorize
from tfschema.diff import Comparison, ObjectChange, Status, patch
from tfschema.split import SplitResult
from tfschema.table import render as columns


def report_patch(comparison: Comparison, object_name: str | None, colors: Palette) -> None:
    rendered = patch(comparison.left, comparison.right, object_name=object_name)
    heading = f"# {comparison.left} -> {comparison.right}"
    if rendered:
        print(colors.heading(heading))
        print(colorize(rendered, colors), end="")
    else:
        print(colors.quiet(f"{heading}: no schema changes"))


def report_table(comparison: Comparison, colors: Palette) -> None:
    """Every change in the comparison, one per line, in aligned columns."""
    print(colors.heading(f"{comparison.left} -> {comparison.right}"))
    if comparison.is_empty:
        print(colors.quiet("  no schema changes"))
        return

    print(columns(comparison.rows, colors), end="")
    print(colors.quiet(_tail(comparison)))


def report_summary(comparison: Comparison, colors: Palette) -> None:
    print(colors.heading(f"{comparison.left} -> {comparison.right}"))
    if comparison.is_empty:
        print(colors.quiet("  no schema changes"))
        return

    for kind, changes in comparison.by_kind().items():
        print(f"  {kind}: {_tally(changes)}")
        for change in changes:
            line = f"{change.status.symbol} {change.name}"
            print(f"    {_paint(line, change.status, colors)}")
    print(colors.quiet(_tail(comparison)))


def report_split(destination: Path, result: SplitResult, colors: Palette) -> None:
    """What a split wrote, for the two commands that write one.

    ``export`` is ``split`` with the generation attached, so the two accounts were
    the same lines twice over, down to the column the section lists are padded into.
    """
    sections = result.metadata.sections
    counted = f"{result.object_count} objects in {len(sections)} sections"
    print(colors.heading(f"{destination}: {counted}"))
    # The label is colored and the padding after it is not, so no escape pair ends
    # up wrapped around whitespace where it is invisible but still in the bytes.
    print(f"  {colors.label('sections')} {', '.join(sections)}")
    if result.metadata.empty_sections:
        print(f"  {colors.label('empty')}    {', '.join(result.metadata.empty_sections)}")
    for warning in result.warnings:
        print(f"  {colors.warning(f'warning: {warning}')}")


def _tail(comparison: Comparison) -> str:
    """The count both human formats end with, worded and colored in one place.

    Both callers print it through :meth:`~tfschema.color.Palette.quiet`, which is
    the half of "cannot drift apart" a previous branch narrowed the wording to avoid
    claiming: the table dimmed it and the summary printed it bare.
    """
    return f"  {len(comparison.rows)} change(s) in {len(comparison.objects())} object(s)"


def _paint(text: str, status: Status, colors: Palette) -> str:
    """One object line, colored the way its status reads in a patch.

    The status names the palette role, so there is nothing to decide here. This was
    a chain of letter comparisons, and a status is now a row of one enum instead.
    """
    paint: Callable[[str], str] = getattr(colors, status.direction)
    return paint(text)


def _tally(changes: list[ObjectChange]) -> str:
    counts: dict[Status, int] = {}
    for change in changes:
        counts[change.status] = counts.get(change.status, 0) + 1
    return ", ".join(f"{counts[status]} {status.verb}" for status in Status if counts.get(status))
