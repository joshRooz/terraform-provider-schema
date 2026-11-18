"""Help text: wrapped where it is prose, verbatim where it is a command, colored once.

Two things used to be true of ``--help`` and are the reason this file exists. Six
commands set a raw formatter to protect an epilog, which also switched off the
wrapping of the description, so ``tfschema diff --help`` printed a 290-character line.
And color in help was CPython's rather than this tool's: ``--color`` had no bearing
on it, ``FORCE_COLOR=0`` did not suppress it although the README said it would, and on
Python 3.11 to 3.13 there was none at all.

So the assertions here are about the decision rather than about the codes: all three
controls must reach help text, and they must reach it the same way they reach every
other byte this tool writes.
"""

from __future__ import annotations

import re

import pytest

from tfschema.cli import main
from tfschema.color import FORCE_COLOR_VARIABLE, NO_COLOR_VARIABLE

_ESCAPES = re.compile(r"\033\[[0-9;]*m")

#: Every subcommand, so nothing is proved on one and assumed for the rest.
SUBCOMMANDS = (
    "validate",
    "lenses",
    "prepare",
    "diff",
    "export",
    "versions",
    "split",
    "merge",
    "lint-commits",
)

#: What ``_colorize``'s argparse theme uses and this tool does not: if any of these
#: appear, CPython's own coloring has leaked through rather than been turned off.
ARGPARSE_OWN_CODES = ("\033[1;35m", "\033[35m", "\033[1;36m", "\033[1;32m", "\033[1;33m")

#: Rendered at the width argparse uses when nothing says otherwise.
WIDTH = 80


def help_text(arguments: list[str], capsys: pytest.CaptureFixture[str]) -> str:
    with pytest.raises(SystemExit) as exit_info:
        main([*arguments, "--help"])
    assert exit_info.value.code == 0
    return capsys.readouterr().out


def description(text: str) -> list[str]:
    """The lines between the usage block and the first section heading."""
    after_usage = text.split("\n\n", maxsplit=1)[1]
    lines: list[str] = []
    for line in after_usage.splitlines():
        if line.endswith(":") and not line.startswith(" "):
            break
        lines.append(line)
    return lines


@pytest.mark.parametrize("subcommand", SUBCOMMANDS)
def test_no_line_of_help_is_wider_than_the_terminal(
    subcommand: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """``diff``'s description was one 290-character line, and ``versions``' 400."""
    for line in description(help_text([subcommand], capsys)):
        assert len(line) <= WIDTH, line


@pytest.mark.parametrize("subcommand", SUBCOMMANDS)
def test_every_description_wraps_to_more_than_one_line(
    subcommand: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every one of them is a paragraph of prose, so every one of them has to wrap."""
    assert len([line for line in description(help_text([subcommand], capsys)) if line]) > 1


def test_a_description_written_as_paragraphs_stays_paragraphs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Wrapping must not run three separate statements into one block of text."""
    lines = description(help_text([], capsys))

    assert lines.count("") >= 2, lines
    assert all(len(line) <= WIDTH for line in lines)


@pytest.mark.parametrize("subcommand", SUBCOMMANDS)
def test_an_epilog_is_returned_exactly_as_it_was_written(
    subcommand: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every line in one is a command a reader copies, and wrapping breaks it."""
    text = help_text([subcommand], capsys)
    _, _, epilog = text.partition("examples:")

    assert epilog.strip(), f"`tfschema {subcommand} --help` has lost its examples"
    for line in epilog.splitlines():
        assert line == line.rstrip(), line
        if line.strip().startswith("tfschema "):
            assert line.startswith("  "), line


@pytest.mark.parametrize("subcommand", ["diff", "export", "split", "merge", "lint-commits"])
def test_an_epilog_is_never_colored(subcommand: str, capsys: pytest.CaptureFixture[str]) -> None:
    """An escape sequence in a command somebody pastes into a shell is a bug."""
    text = help_text([subcommand, "--color", "always"], capsys)
    _, _, epilog = text.partition("\nexamples:")

    assert epilog.strip()
    assert "\033[" not in epilog, epilog


def test_color_always_paints_the_usage_prefix_the_name_and_the_headings(
    capsys: pytest.CaptureFixture[str],
) -> None:
    text = help_text(["diff", "--color", "always"], capsys)

    assert text.startswith("\033[1;34musage:\033[0m \033[1mtfschema diff\033[0m ")
    assert "\033[1;34mpositional arguments:\033[0m" in text
    assert "\033[1;34moptions:\033[0m" in text


def test_color_changes_nothing_but_the_escapes(capsys: pytest.CaptureFixture[str]) -> None:
    """Color goes on after the layout, so no column argparse computed may move."""
    colored = help_text(["diff", "--color", "always"], capsys)
    plain = help_text(["diff", "--color", "never"], capsys)

    assert _ESCAPES.sub("", colored) == plain


@pytest.mark.parametrize("subcommand", SUBCOMMANDS)
def test_color_never_leaves_no_escape_anywhere(
    subcommand: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Including argparse's own, which Python 3.14 would otherwise write itself."""
    monkeypatch.setenv(FORCE_COLOR_VARIABLE, "1")

    text = help_text([subcommand, "--color", "never"], capsys)

    assert "\033[" not in text, text


@pytest.mark.parametrize("subcommand", SUBCOMMANDS)
def test_no_color_of_argparse_s_own_ever_reaches_the_output(
    subcommand: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Python 3.14 colorizes help with a palette unrelated to this tool's."""
    monkeypatch.setenv(FORCE_COLOR_VARIABLE, "1")

    text = help_text([subcommand], capsys)

    for code in ARGPARSE_OWN_CODES:
        assert code not in text, code


def test_no_color_suppresses_help_color(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(FORCE_COLOR_VARIABLE, "1")
    monkeypatch.setenv(NO_COLOR_VARIABLE, "1")

    assert "\033[" not in help_text(["diff"], capsys)


def test_force_color_zero_suppresses_help_color(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Which is the one CPython's own help coloring does not honor, verified.

    ``FORCE_COLOR=0`` is off everywhere else in this tool and everywhere else in the
    ecosystem, and README.md says so; argparse's 3.14 coloring ignored it.
    """
    monkeypatch.setenv(FORCE_COLOR_VARIABLE, "0")

    assert "\033[" not in help_text(["diff"], capsys)


def test_force_color_colors_help_in_a_pipe(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The case ``FORCE_COLOR`` exists for: a continuous integration log."""
    monkeypatch.setenv(FORCE_COLOR_VARIABLE, "1")

    assert help_text(["diff"], capsys).startswith("\033[1;34musage:\033[0m")


def test_a_pipe_gets_plain_help(capsys: pytest.CaptureFixture[str]) -> None:
    """Captured output is not a terminal, which is what ``auto`` asks about."""
    assert "\033[" not in help_text(["diff"], capsys)


@pytest.mark.parametrize("spelling", [["--color", "always"], ["--color=always"]])
def test_the_pre_scan_reads_either_spelling_argparse_accepts(
    spelling: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    """``--help`` exits during parsing, so the mode is read off argv beforehand."""
    assert help_text(["diff", *spelling], capsys).startswith("\033[1;34musage:")


def test_a_mode_the_parser_would_reject_is_left_for_the_parser_to_reject() -> None:
    """The pre-scan decides about color, and nothing else."""
    with pytest.raises(SystemExit) as exit_info:
        main(["diff", "--color", "mauve", "random", "3.8.0", "3.9.1"])
    assert exit_info.value.code == 2
