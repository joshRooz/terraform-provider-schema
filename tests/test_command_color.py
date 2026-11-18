"""Which commands write color, and which never do.

One decision governs every byte, which makes the interesting cases the exceptions:
``merge`` writes a schema document and ``lenses`` two tab-separated fields, so neither
takes ``--color`` at all, and ``--format tsv`` and ``--format json`` are written
undecorated however the run was asked to color itself.
"""

from __future__ import annotations

import pytest

from tfschema.cli import main
from tfschema.color import Palette
from tfschema.commands.formats import FORMATS, Rendering, format_named
from tfschema.diff import compare

from .conftest import REPOSITORY_ROOT, side

MANIFEST = str(REPOSITORY_ROOT / "providers.json")

#: The two formats a program consumes, and the one command that writes a document.
MACHINE_FORMATS = ("tsv", "json")

#: The commands whose whole output is for something other than a reader.
MACHINE_COMMANDS = ("merge", "lenses")


def help_text(subcommand: str, capsys: pytest.CaptureFixture[str]) -> str:
    with pytest.raises(SystemExit):
        main([subcommand, "--help"])
    return capsys.readouterr().out


@pytest.mark.parametrize("subcommand", MACHINE_COMMANDS)
def test_a_command_that_writes_machine_output_takes_no_color_flag(
    subcommand: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Offering the flag would be offering to break the thing the output is for."""
    assert "--color" not in help_text(subcommand, capsys)


def test_lenses_writes_no_escape_whatever_the_environment_says(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FORCE_COLOR", "1")

    assert main(["lenses", "--manifest", MANIFEST]) == 0
    assert "\033[" not in capsys.readouterr().out


@pytest.mark.parametrize("name", MACHINE_FORMATS)
def test_a_machine_format_ignores_an_enabled_palette(
    name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Asserted of the renderer, not only of the flag that decides which to call.

    ``--format tsv --color always`` reaches the renderer with a disabled palette
    because the dispatch refuses to color a machine format; this is the second
    half, that the renderer would not color even if it were handed a live one.
    """
    comparison = compare(side("random/1.17", "3.8.0"), side("random/1.17", "3.9.1"))

    format_named(name).write(Rendering([comparison], Palette(enabled=True), None))

    assert "\033[" not in capsys.readouterr().out


def test_the_formats_a_program_consumes_are_declared_uncolored() -> None:
    """An escape sequence breaks the awk query one exists for and the other's parse."""
    assert not any(FORMATS[name].colored for name in MACHINE_FORMATS)
    assert all(FORMATS[name].colored for name in ("summary", "table", "patch"))


def test_validate_names_what_it_declares_through_the_palette(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The group headings are labels; the aside about --lens is incidental."""
    status = main(["validate", "--manifest", MANIFEST, "--color", "always"])
    lines = capsys.readouterr().out.splitlines()

    assert status == 0
    assert lines[0].startswith("\033[1m"), lines[0]
    matrix = next(line for line in lines if "default lens matrix" in line)
    assert "\033[1;34mdefault lens matrix (2):\033[0m" in matrix
    assert "\033[2m    any other Terraform version can be named with --lens\033[0m" in lines


def test_validate_is_plain_when_its_output_is_redirected(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["validate", "--manifest", MANIFEST]) == 0
    assert "\033[" not in capsys.readouterr().out
