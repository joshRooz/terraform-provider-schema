"""Documentation that is checked rather than trusted.

Examples are the first thing a reader copies and the first thing to rot, and this
repository has already shipped help text that named a flag nothing accepted. So every
``tfschema`` invocation in EXAMPLES.md and in every ``--help`` epilog is parsed back
out and checked against the parser that would run it: the subcommand must exist and
each long flag must be one that subcommand accepts, and a flag with a fixed set of
values must be given one of them. The README is held to the same rule, because it is
where a reader starts.

What this cannot check is whether the output quoted alongside an example is still what
the command prints. That needs the network and real Terraform, so it stays a manual
step — which is the reason the examples are written to be re-runnable verbatim.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tfschema.cli import main

from .conftest import REPOSITORY_ROOT

COOKBOOK = REPOSITORY_ROOT / "EXAMPLES.md"

#: Every document that invites a reader to run something.
DOCUMENTS = (COOKBOOK, REPOSITORY_ROOT / "README.md")

#: The subcommands whose ``--help`` carries examples, which is now all of them: both
#: README.md and ``tfschema --help`` claim as much, and three of them used to make
#: the claim false. Listed rather than discovered, so deleting an epilog fails here
#: instead of passing vacuously.
DOCUMENTED = (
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

#: Below this, the parser below has stopped finding commands and is proving nothing.
LEAST_EXPECTED = 5

_ESCAPES = re.compile(r"\033\[[0-9;]*m")
#: How argparse prints a flag that takes a fixed set of values: ``--format {a,b,c}``.
_CHOICES = re.compile(r"(--[a-z-]+) \{([^}]+)\}")
_PIPE_OR_REDIRECT = re.compile(r"[|>]")


def _invocations(text: str) -> list[list[str]]:
    """Every ``tfschema`` command in a block of text, as its own token list.

    Only a line that starts with the program name is read, which leaves alone the
    ``docker run`` and ``terraform`` lines that happen to mention it. Everything from
    the first pipe or redirect onwards belongs to ``awk``, ``cut`` or the shell.
    """
    joined = text.replace("\\\n", " ")
    commands = []
    for line in joined.splitlines():
        stripped = line.strip()
        if not stripped.startswith("tfschema "):
            continue
        head = _PIPE_OR_REDIRECT.split(stripped, maxsplit=1)[0]
        commands.append(head.split())
    return commands


def _help(subcommand: str, capsys: pytest.CaptureFixture[str]) -> str:
    """What ``tfschema <subcommand> --help`` prints, with any color stripped."""
    with pytest.raises(SystemExit) as exit_info:
        main([subcommand, "--help"])
    assert exit_info.value.code == 0
    return _ESCAPES.sub("", capsys.readouterr().out)


def _check(invocations: list[list[str]], where: str, capsys: pytest.CaptureFixture[str]) -> None:
    for tokens in invocations:
        subcommand = tokens[1]
        if subcommand.startswith("-"):
            continue
        text = _help(subcommand, capsys)
        choices = {flag: values.split(",") for flag, values in _CHOICES.findall(text)}
        for position, token in enumerate(tokens[2:], start=2):
            if not token.startswith("--"):
                continue
            assert token in text, f"{where}: `tfschema {subcommand}` has no {token}"
            # A documented --format json is worth nothing if json is not a choice,
            # which is exactly how this repository once shipped one.
            if token in choices and position + 1 < len(tokens):
                value = tokens[position + 1]
                if not value.startswith("-"):
                    assert value in choices[token], (
                        f"{where}: `{token} {value}` is not one of {choices[token]}"
                    )


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda path: path.name)
def test_every_documented_command_is_one_the_tool_accepts(
    document: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    invocations = _invocations(document.read_text(encoding="utf-8"))
    assert len(invocations) >= LEAST_EXPECTED, f"{document.name} changed shape; this proves nothing"
    _check(invocations, document.name, capsys)


def test_every_subcommand_keeps_its_examples(capsys: pytest.CaptureFixture[str]) -> None:
    for subcommand in DOCUMENTED:
        text = _help(subcommand, capsys)
        _, _, epilog = text.partition("examples:")
        assert epilog.strip(), f"`tfschema {subcommand} --help` has lost its examples"
        _check(_invocations(epilog), f"{subcommand} --help", capsys)


def test_the_top_level_help_points_at_the_cookbook(capsys: pytest.CaptureFixture[str]) -> None:
    """Examples nobody can find are examples nobody reads."""
    with pytest.raises(SystemExit):
        main(["--help"])
    text = _ESCAPES.sub("", capsys.readouterr().out)

    assert COOKBOOK.name in text
    _check(_invocations(text), "tfschema --help", capsys)
