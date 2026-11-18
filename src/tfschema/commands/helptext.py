"""One help formatter for every parser: descriptions wrapped, epilogs verbatim.

Six commands used to set :class:`argparse.RawDescriptionHelpFormatter` to protect an
epilog, which also switched off the wrapping of the description, so ``diff``'s
description printed as a single 290-character line while the three commands with no
epilog wrapped neatly. The two halves want opposite treatment and argparse offers one
switch for both, so the switch is replaced here: a description is wrapped paragraph by
paragraph, and the epilog the formatter was built with is returned exactly as written.

Color is the second half of the same decision. Python 3.14's argparse colorizes
usage, headings and flag names with a palette of its own, which honors ``NO_COLOR``
but not ``FORCE_COLOR=0``, answers to no ``--color``, and does not exist at all on
3.11; so argparse's is turned off and this tool's :class:`~tfschema.color.Palette`
is what paints help text, identically on every supported version.
"""

from __future__ import annotations

import argparse
import re
import sys
import textwrap
from collections.abc import Iterator
from typing import Any

from tfschema.color import Palette

#: ``argparse`` colorizes its own help from Python 3.14, and the argument that turns
#: that off arrived with it. Passing ``color`` to an older :class:`~argparse.ArgumentParser`
#: is a ``TypeError``, so it is only passed where argparse understands it.
_ARGPARSE_COLORS_ITSELF = sys.version_info >= (3, 14)

#: What argparse puts in front of a usage line, and the anchor this module repaints.
_USAGE_PREFIX = "usage: "

_BLANK_LINE = re.compile(r"\n[ \t]*\n")
_WHITESPACE = re.compile(r"\s+")


def parser_options(colors: Palette, epilog: str | None = None) -> dict[str, Any]:
    """The help-formatting arguments every parser in this tool is built with.

    Returned as a mapping rather than passed one by one because the ``color``
    argument has to be absent, not false, on a Python that has never heard of it.
    """
    options: dict[str, Any] = {"formatter_class": formatter_for(colors, epilog)}
    if _ARGPARSE_COLORS_ITSELF:
        options["color"] = False
    return options


def formatter_for(colors: Palette, epilog: str | None = None) -> type[argparse.HelpFormatter]:
    """A formatter bound to one palette and one epilog.

    argparse builds a formatter itself, with only ``prog``, so a formatter that needs
    to know anything else has to be a class that already does. A subclass per parser
    is cheaper than it looks: one is built per parser, once, at startup.
    """

    class Formatter(_ColoredHelpFormatter):
        _colors = colors
        _epilog = epilog

    return Formatter


class _ColoredHelpFormatter(argparse.HelpFormatter):
    """Help text as this tool writes it. Built through :func:`formatter_for`."""

    #: Overridden per parser by :func:`formatter_for`. Plain is the safe default:
    #: a formatter nobody bound a decision to writes no color.
    _colors: Palette = Palette(enabled=False)
    _epilog: str | None = None

    def __init__(
        self,
        prog: str,
        indent_increment: int = 2,
        max_help_position: int = 24,
        width: int | None = None,
    ) -> None:
        super().__init__(prog, indent_increment, max_help_position, width)
        self._program = prog
        self._headings: list[str] = []

    def _fill_text(self, text: str, width: int, indent: str) -> str:
        """Wrap a description to the terminal; leave an epilog exactly as written.

        Paragraph by paragraph, because a description with blank lines in it means
        them: ``tfschema --help`` says three separate things, and
        :func:`textwrap.fill` over the lot would run them into one block.
        """
        if self._epilog is not None and text == self._epilog:
            return "".join(indent + line for line in text.splitlines(keepends=True))
        return "\n\n".join(
            textwrap.fill(paragraph, width, initial_indent=indent, subsequent_indent=indent)
            for paragraph in _paragraphs(text)
        )

    def start_section(self, heading: str | None) -> None:
        """Record the heading, so :meth:`format_help` can find the line it lands on."""
        if heading is not None and heading is not argparse.SUPPRESS:
            self._headings.append(heading)
        super().start_section(heading)

    def format_help(self) -> str:
        """The laid-out help, colored afterward so no width argparse computed moves.

        Color goes on last deliberately. ``usage:`` could be colored through the
        prefix :meth:`argparse.HelpFormatter.add_usage` accepts, but argparse measures
        that prefix to indent a usage line that wraps, so eleven characters of escape
        would push every continuation line eleven columns right. Painting the laid-out
        text instead leaves every width argparse computed exactly as it computed it.
        """
        rendered = super().format_help()
        if not self._colors.enabled:
            return rendered
        return self._paint_headings(self._paint_usage(rendered))

    def _paint_usage(self, rendered: str) -> str:
        """The ``usage:`` prefix, and the program name argparse always writes after it.

        Anchored at the start of the text rather than searched for: argparse writes
        the usage first and the prefix is the first thing in it. A prefix that is not
        there — argparse borrows this formatter with an empty one to work out a
        subcommand's program name — leaves the text alone rather than guessing.
        """
        if not rendered.startswith(_USAGE_PREFIX):
            return rendered
        rest = rendered[len(_USAGE_PREFIX) :]
        painted = self._colors.label(_USAGE_PREFIX.rstrip()) + " "
        if rest.startswith(self._program):
            return painted + self._colors.heading(self._program) + rest[len(self._program) :]
        return painted + rest

    def _paint_headings(self, rendered: str) -> str:
        """Each section heading argparse was asked to write, by the name it was given.

        Matched against the headings recorded on the way through rather than against
        anything that merely looks like one, so a line of a description or an epilog
        that happens to end in a colon is left alone.
        """
        wanted = {f"{heading}:" for heading in self._headings}
        painted = []
        for line in rendered.split("\n"):
            stripped = line.strip()
            if stripped in wanted:
                indent = line[: len(line) - len(line.lstrip())]
                painted.append(indent + self._colors.label(stripped))
            else:
                painted.append(line)
        return "\n".join(painted)


def _paragraphs(text: str) -> Iterator[str]:
    """One description as the paragraphs it was written as, each on a single line.

    Whitespace inside a paragraph is collapsed, which is what lets a description be
    written as an indented triple-quoted string and still wrap as prose.
    """
    for chunk in _BLANK_LINE.split(text.strip()):
        squashed = _WHITESPACE.sub(" ", chunk).strip()
        if squashed:
            yield squashed
