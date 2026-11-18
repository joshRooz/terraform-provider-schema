"""Color for everything a person reads, and the four ways to turn it off.

A patch is the output most worth coloring and the one most often piped, so the
default is ``auto``: color when the stream being written to is a terminal, and plain
bytes the moment it is not. That way ``| awk`` and ``> changes.patch`` get exactly
what they would have got before, and nobody has to remember a flag.

Four controls, in descending priority:

* ``--color never`` or ``--color always``, because an explicit instruction wins.
* ``NO_COLOR``, honored as https://no-color.org specifies it — present and not
  empty, whatever its value.
* ``FORCE_COLOR``, which is how a continuous integration log keeps color despite
  not being a terminal. ``FORCE_COLOR=0`` means off, as it does everywhere else.
* whether the stream being written to is a terminal.

One decision governs every byte of color this tool writes: the three human
``diff`` formats, the status lines and warnings of the other commands, the error
prefix on standard error, and the help text. The stream is a parameter because the
decision is about the stream: standard output redirected to a file while standard
error is still a terminal must color the error and nothing else.

The codes are the eight basic foreground colors, bold, and the two combined, with no
256-color or true-color escapes, because those are the ones a terminal that
understands ANSI at all can be relied on to render. ``dim`` is in the set but
deliberately decorative only; see the invariants below.

Three invariants this codebase already follows, written down so it keeps following
them:

1. **Every color is paired with a glyph or a word carrying the same fact.** A
   summary line marks its direction with ``+``, ``~`` or ``-`` and a table names the
   change itself, so red/green color blindness costs a reader nothing, and so does
   a terminal that renders no color at all.
2. **No role uses dim alone to carry information.** Dim is the least portable code
   in the set — some terminals render it near-invisible — so the column names of a
   table are :meth:`Palette.label` and ``quiet`` is left to genuinely incidental
   text: a trailing count, "no schema changes".
3. **Machine formats and epilogs are never colored.** ``--format tsv`` and
   ``--format json`` are written undecorated whatever ``--color`` asked for, because
   an escape sequence lands in the field or in the document; every line of a help
   epilog is a command meant to be copied, and an escape in a copied command is a
   bug.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import TextIO

#: Present and non-empty disables color, whatever the value.
NO_COLOR_VARIABLE = "NO_COLOR"

#: Enables color even when output is not a terminal. Carries a level in practice
#: rather than a flag, and the convention every implementation follows is that 0
#: means off.
FORCE_COLOR_VARIABLE = "FORCE_COLOR"

#: What ``--color`` accepts. ``auto`` is the default.
MODES = ("auto", "always", "never")

_RESET = "\033[0m"
_BOLD = "\033[1m"
_DIM = "\033[2m"
_RED = "\033[31m"
_GREEN = "\033[32m"
_YELLOW = "\033[33m"
_CYAN = "\033[36m"
_BOLD_RED = "\033[1;31m"
_BOLD_BLUE = "\033[1;34m"


@dataclass(frozen=True)
class Palette:
    """How to mark up output, or how not to.

    Eight roles, each named for what it means rather than for the color it is: a
    renderer asks for ``removed`` and never for red, which is what lets the codes
    change in one place.
    """

    enabled: bool

    def _wrap(self, text: str, code: str) -> str:
        return f"{code}{text}{_RESET}" if self.enabled and text else text

    def added(self, text: str) -> str:
        return self._wrap(text, _GREEN)

    def removed(self, text: str) -> str:
        return self._wrap(text, _RED)

    def changed(self, text: str) -> str:
        return self._wrap(text, _CYAN)

    def heading(self, text: str) -> str:
        return self._wrap(text, _BOLD)

    def label(self, text: str) -> str:
        """A word that names something: a column heading, a section of help text.

        Bold blue rather than dim, because a label carries information and dim is the
        one code in this set a terminal is liable to render near-invisible.
        """
        return self._wrap(text, _BOLD_BLUE)

    def quiet(self, text: str) -> str:
        """Incidental text, which a reader loses nothing by not seeing."""
        return self._wrap(text, _DIM)

    def warning(self, text: str) -> str:
        return self._wrap(text, _YELLOW)

    def error(self, text: str) -> str:
        return self._wrap(text, _BOLD_RED)


def palette(mode: str = "auto", stream: TextIO | None = None) -> Palette:
    """Decide once, at the edge, whether this run writes color to ``stream``.

    ``stream`` is what ``auto`` asks about, and defaults to standard output because
    that is where all but one of this tool's bytes go. The exception is the error
    prefix, which is decided about standard error: the two streams can be redirected
    independently, and a terminal that still has one of them deserves color on it.
    """
    if mode == "never":
        return Palette(enabled=False)
    if mode == "always":
        return Palette(enabled=True)

    if _set(NO_COLOR_VARIABLE):
        return Palette(enabled=False)

    forced = _forced()
    if forced is not None:
        return Palette(enabled=forced)
    return Palette(enabled=_is_terminal(stream))


def colorize(patch: str, colors: Palette) -> str:
    """Mark up a unified diff the way git does, so it reads the same way.

    Classified by the first character, which is what unified diff guarantees: a
    header line, a hunk header, an added line, a removed line, or context. The
    file headers are checked before the add and remove markers, because ``---``
    and ``+++`` would otherwise be read as a removal and an addition.
    """
    if not colors.enabled or not patch:
        return patch

    marked = []
    for line in patch.splitlines(keepends=True):
        if line.startswith(("---", "+++")):
            marked.append(colors.heading(line.rstrip("\n")) + _newline(line))
        elif line.startswith("@@"):
            marked.append(colors.changed(line.rstrip("\n")) + _newline(line))
        elif line.startswith("+"):
            marked.append(colors.added(line.rstrip("\n")) + _newline(line))
        elif line.startswith("-"):
            marked.append(colors.removed(line.rstrip("\n")) + _newline(line))
        else:
            marked.append(line)
    return "".join(marked)


def _newline(line: str) -> str:
    """Keep the line ending the input had, including not having one."""
    return "\n" if line.endswith("\n") else ""


def _set(name: str) -> bool:
    return bool(os.environ.get(name))


def _forced() -> bool | None:
    """``FORCE_COLOR`` as a tri-state: on, off, or not expressed.

    It is conventionally a level rather than a flag, so ``0`` is a request for no
    color and anything else non-empty is a request for color. Reading it as merely
    present would turn ``FORCE_COLOR=0`` into the opposite of what it asks for.
    """
    value = os.environ.get(FORCE_COLOR_VARIABLE)
    if not value:
        return None
    return value.strip() != "0"


def _is_terminal(stream: TextIO | None) -> bool:
    """Whether to color by default. A stream that cannot say is treated as not one."""
    target = stream if stream is not None else sys.stdout
    try:
        return bool(target.isatty())
    except (AttributeError, ValueError):
        # A stream can be closed, and a substituted one may not answer at all.
        return False
