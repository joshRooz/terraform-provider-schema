"""Color, and the four ways to turn it off.

The rules matter more than the codes: a redirect or a pipe must get exactly the bytes
it would have got before color existed, because `--format patch > changes.patch` and
`| less` are both ordinary uses.
"""

from __future__ import annotations

import io
import sys

import pytest

from tfschema.color import (
    FORCE_COLOR_VARIABLE,
    NO_COLOR_VARIABLE,
    Palette,
    colorize,
    palette,
)
from tfschema.diff import Status
from tfschema.rows import Direction

#: Every role, and the code it is asked to be. Written out rather than read off the
#: module, because the point of the test is that the codes do not drift: a role
#: renamed or recolored by accident is what this catches.
ROLES = {
    "added": "\033[32m",
    "removed": "\033[31m",
    "changed": "\033[36m",
    "heading": "\033[1m",
    "label": "\033[1;34m",
    "quiet": "\033[2m",
    "warning": "\033[33m",
    "error": "\033[1;31m",
}

_DIM = "\033[2m"

PATCH = """\
--- random/1.17 3.8.0/resource_schemas/random_string.json
+++ random/1.17 3.9.1/resource_schemas/random_string.json
@@ -1,4 +1,4 @@
 {
-  "old": true,
+  "new": true,
 }
"""


class FakeStream(io.StringIO):
    def __init__(self, terminal: bool) -> None:
        super().__init__()
        self._terminal = terminal

    def isatty(self) -> bool:
        return self._terminal


def test_a_terminal_gets_color() -> None:
    assert palette("auto", FakeStream(terminal=True)).enabled is True


def test_a_pipe_does_not() -> None:
    """The default has to be safe, because piping a patch is an ordinary thing to do."""
    assert palette("auto", FakeStream(terminal=False)).enabled is False


def test_an_explicit_choice_beats_the_terminal() -> None:
    assert palette("always", FakeStream(terminal=False)).enabled is True
    assert palette("never", FakeStream(terminal=True)).enabled is False


@pytest.mark.parametrize("value", ["1", "true", "anything at all"])
def test_no_color_disables_whatever_its_value(value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """https://no-color.org: present and not empty, regardless of the value."""
    monkeypatch.setenv(NO_COLOR_VARIABLE, value)
    assert palette("auto", FakeStream(terminal=True)).enabled is False


def test_an_empty_no_color_is_not_a_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(NO_COLOR_VARIABLE, "")
    assert palette("auto", FakeStream(terminal=True)).enabled is True


def test_force_color_survives_not_being_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Which is how a continuous integration log keeps its color."""
    monkeypatch.setenv(FORCE_COLOR_VARIABLE, "1")
    assert palette("auto", FakeStream(terminal=False)).enabled is True


def test_force_color_carries_a_level_and_zero_means_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It is a level in practice, not a flag: this project's own sandbox sets it to 3.

    Reading it as merely present would make FORCE_COLOR=0 turn color on, which is
    the opposite of what every other implementation does with it.
    """
    monkeypatch.setenv(FORCE_COLOR_VARIABLE, "3")
    assert palette("auto", FakeStream(terminal=False)).enabled is True

    monkeypatch.setenv(FORCE_COLOR_VARIABLE, "0")
    assert palette("auto", FakeStream(terminal=True)).enabled is False


def test_no_color_wins_over_force_color(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(NO_COLOR_VARIABLE, "1")
    monkeypatch.setenv(FORCE_COLOR_VARIABLE, "1")
    assert palette("auto", FakeStream(terminal=True)).enabled is False


def test_an_explicit_choice_beats_both_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(NO_COLOR_VARIABLE, "1")
    assert palette("always", FakeStream(terminal=False)).enabled is True


def test_a_disabled_palette_changes_nothing() -> None:
    plain = Palette(enabled=False)
    assert plain.added("+ x") == "+ x"
    assert plain.removed("- x") == "- x"
    assert colorize(PATCH, plain) == PATCH


def test_an_enabled_palette_leaves_the_text_recoverable() -> None:
    marked = Palette(enabled=True).added("+ x")
    assert marked != "+ x"
    assert "+ x" in marked
    assert marked.endswith("\033[0m")


def test_empty_text_is_not_wrapped() -> None:
    """An escape pair around nothing is noise in the output and in a terminal."""
    assert Palette(enabled=True).added("") == ""


def test_the_file_headers_are_not_read_as_additions_and_removals() -> None:
    """``---`` and ``+++`` start with the add and remove markers, so order matters."""
    lines = colorize(PATCH, Palette(enabled=True)).splitlines()

    bold = "\033[1m"
    assert lines[0].startswith(bold), lines[0]
    assert lines[1].startswith(bold), lines[1]


def test_each_kind_of_line_is_marked_differently() -> None:
    lines = colorize(PATCH, Palette(enabled=True)).splitlines()

    assert lines[2].startswith("\033[36m"), "hunk header"
    assert lines[4].startswith("\033[31m"), "removed"
    assert lines[5].startswith("\033[32m"), "added"
    # Context lines carry no markup at all, which is what keeps a patch readable.
    assert lines[3] == " {"
    assert lines[6] == " }"


def test_coloring_preserves_every_line_and_its_text() -> None:
    """A colored patch must still be the same patch once the escapes are stripped."""
    marked = colorize(PATCH, Palette(enabled=True))

    stripped = marked
    for code in ("\033[0m", "\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[36m"):
        stripped = stripped.replace(code, "")
    assert stripped == PATCH


def test_an_empty_patch_stays_empty() -> None:
    assert colorize("", Palette(enabled=True)) == ""


def test_a_final_line_without_a_newline_does_not_gain_one() -> None:
    assert colorize("+added", Palette(enabled=True)).endswith("\033[0m")
    assert "\n" not in colorize("+added", Palette(enabled=True))


def test_every_direction_a_change_can_travel_names_a_palette_role() -> None:
    """The domain layer names the role as data rather than importing this module.

    :class:`tfschema.rows.Direction` is spelled the way the palette's methods are
    spelled, and the summary and the table both reach a method by that name, so a
    renamed method here would be an attribute error at a user's terminal. Nothing but
    this test ties the two spellings together.
    """
    colors = Palette(enabled=False)
    for direction in Direction:
        assert callable(getattr(colors, direction)), direction


def test_every_object_status_is_painted_by_a_role_that_exists() -> None:
    """A status names its palette role through the direction it travels."""
    colors = Palette(enabled=False)
    for status in Status:
        assert callable(getattr(colors, status.direction)), status


@pytest.mark.parametrize(("role", "code"), sorted(ROLES.items()))
def test_each_role_writes_the_code_it_claims(role: str, code: str) -> None:
    marked: str = getattr(Palette(enabled=True), role)("x")
    assert marked == f"{code}x\033[0m"


@pytest.mark.parametrize("role", sorted(ROLES))
def test_every_role_is_a_no_op_when_color_is_off(role: str) -> None:
    """Eight roles, one switch: a disabled palette has to be the identity everywhere."""
    plain: str = getattr(Palette(enabled=False), role)("x")
    assert plain == "x"
    assert getattr(Palette(enabled=True), role)("") == ""


def test_only_quiet_uses_dim() -> None:
    """The second invariant, as a test.

    Dim is the least portable code in the set, so no role that carries information
    may be built on it: the column names of a table are a label, and dim is left to
    text a reader loses nothing by not seeing.
    """
    dimmed = [role for role, code in ROLES.items() if _DIM in code]
    assert dimmed == ["quiet"]


def test_the_error_role_is_louder_than_a_warning() -> None:
    """Both are failures a reader must see, and one is the end of the run."""
    assert ROLES["error"].startswith("\033[1;")
    assert not ROLES["warning"].startswith("\033[1;")


def test_the_decision_is_about_the_stream_it_is_asked_about() -> None:
    """A redirect takes one stream, not both.

    ``tfschema diff > changes.patch`` leaves standard error on the terminal, and the
    ``error:`` prefix written to it must be colored; the patch in the file must not
    be. The same run, so the same four controls — a different stream.
    """
    redirected, terminal = FakeStream(terminal=False), FakeStream(terminal=True)

    assert palette("auto", redirected).enabled is False
    assert palette("auto", terminal).enabled is True


def test_a_stream_that_is_not_named_is_standard_output() -> None:
    """Which keeps every existing caller's behavior exactly as it was."""
    assert palette("auto").enabled is palette("auto", sys.stdout).enabled


@pytest.mark.parametrize("mode", ["never", "always"])
def test_an_explicit_mode_ignores_the_stream_entirely(mode: str) -> None:
    for terminal in (True, False):
        assert palette(mode, FakeStream(terminal=terminal)).enabled is (mode == "always")
