"""The five ways ``tfschema diff`` writes a comparison out, as one table.

A format used to be four agreements between four places: an entry in a help-text
dictionary, membership of a tuple of the ones a program consumes, a branch in an
if/elif chain, and a second branch in the function that rendered the machine
formats. Nothing tied them, and the chain's ``else`` meant "summary", so a format
whose name reached the dispatch misspelled rendered a summary rather than failing.

Here one record carries all of it: what ``--format`` says the format is for, whether
``--color`` has any bearing on it, and the function that writes it. Adding a format
is one entry plus the function it names, and the dispatch is a lookup that refuses a
name it does not know.

The insertion order of :data:`FORMATS` is load bearing twice over: it is the order
``--format`` lists its choices in, and the order the clauses of its help text appear.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from tfschema.color import Palette
from tfschema.commands.report import report_patch, report_summary, report_table
from tfschema.diff import Comparison, DiffError
from tfschema.payload import render as json_document
from tfschema.rows import render as tsv_document


@dataclass(frozen=True)
class Rendering:
    """What a renderer is given: the comparisons, and the two decisions behind them.

    One record rather than three parameters, so that a format which needs none of
    them still has the same signature as the one that needs all three, and the
    dispatch does not have to know which is which.
    """

    comparisons: Sequence[Comparison]
    colors: Palette
    object_name: str | None


@dataclass(frozen=True)
class Format:
    """One output format: what it is for, whether it is colored, and how to write it."""

    #: The clause ``--format``'s help text carries for this format.
    description: str
    #: Whether ``--color`` reaches it. The formats a program consumes are never
    #: colored: an escape sequence in a tab-separated field breaks the awk query the
    #: format exists for, and in JSON it breaks the parse.
    colored: bool
    #: Writes the comparisons to standard output. Printing is this layer's job.
    write: Callable[[Rendering], None]


def _write_summary(rendering: Rendering) -> None:
    for comparison in rendering.comparisons:
        report_summary(comparison, rendering.colors)


def _write_table(rendering: Rendering) -> None:
    for position, comparison in enumerate(rendering.comparisons):
        # A blank line between blocks: each table carries a heading row of its own,
        # and two of them running together are hard to tell apart.
        if position:
            print()
        report_table(comparison, rendering.colors)


def _write_patch(rendering: Rendering) -> None:
    for comparison in rendering.comparisons:
        report_patch(comparison, rendering.object_name, rendering.colors)


def _write_tsv(rendering: Rendering) -> None:
    rows = (row for comparison in rendering.comparisons for row in comparison.rows)
    print(tsv_document(rows), end="")


def _write_json(rendering: Rendering) -> None:
    print(json_document(rendering.comparisons), end="")


#: ``summary`` is the default because the first question is always which objects
#: moved; the other four answer the follow-up.
FORMATS = {
    "summary": Format(
        description="which objects changed, grouped by kind",
        colored=True,
        write=_write_summary,
    ),
    "table": Format(
        description="the same rows, aligned into columns for reading",
        colored=True,
        write=_write_table,
    ),
    "tsv": Format(
        description="the same rows, tab separated, for awk",
        colored=False,
        write=_write_tsv,
    ),
    "json": Format(
        description="the same rows as one versioned document, for a program",
        colored=False,
        write=_write_json,
    ),
    "patch": Format(
        description="the full text, as a unified diff per object",
        colored=True,
        write=_write_patch,
    ),
}

#: What a bare ``tfschema diff`` renders.
DEFAULT_FORMAT = "summary"


def format_named(name: str) -> Format:
    """One format by name, refusing anything else rather than picking a default.

    ``--format``'s ``choices`` already constrains what reaches here from a command
    line, so this guards the internal lookup: the chain this replaced treated an
    unrecognized name as a request for a summary, which is how a mistyped format once
    rendered the wrong thing quietly.
    """
    chosen = FORMATS.get(name)
    if chosen is None:
        raise DiffError(f"unknown output format {name!r}; known: {', '.join(FORMATS)}")
    return chosen


def format_help() -> str:
    """``--format``'s help text, assembled from the table so the two cannot drift."""
    clauses = "; ".join(f"{name}: {chosen.description}" for name, chosen in FORMATS.items())
    return f"{clauses} (default: {DEFAULT_FORMAT})"
