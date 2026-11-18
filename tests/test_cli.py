"""The command line surface: exit statuses, and that failures are reported not raised."""

from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

import pytest

from tfschema.cli import main, version_banner
from tfschema.commands.formats import DEFAULT_FORMAT, FORMATS, format_named
from tfschema.diff import DiffError

from .conftest import FIXTURES, REPOSITORY_ROOT

MANIFEST = str(REPOSITORY_ROOT / "providers.json")


def test_validate_reports_what_is_declared(capsys: pytest.CaptureFixture[str]) -> None:
    status = main(["validate", "--manifest", MANIFEST])
    output = capsys.readouterr().out

    assert status == 0
    assert "valid, layout version 1" in output
    assert "default lens matrix (2)" in output
    assert "any other Terraform version can be named with --lens" in output
    assert "hashicorp/aws" in output


def test_an_invalid_manifest_is_reported_and_exits_non_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = tmp_path / "providers.json"
    manifest.write_text('{"layout_version": 7}', encoding="utf-8")

    status = main(["validate", "--manifest", str(manifest)])

    assert status == 1
    assert capsys.readouterr().err.startswith("error: ")


class TerminalStream(io.StringIO):
    """A stream that says it is a terminal, which is what ``auto`` asks about."""

    def isatty(self) -> bool:
        return True


def test_the_error_prefix_is_decided_about_standard_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``tfschema diff > changes.patch`` leaves the failure on a terminal.

    Standard output is captured and so is not a terminal, standard error is one, and
    the two are redirected independently: the decision has to be about the stream it
    is deciding for, or a redirect of one silences the color on the other.
    """
    stderr = TerminalStream()
    monkeypatch.setattr(sys, "stderr", stderr)

    assert main(["validate", "--manifest", str(tmp_path / "absent.json")]) == 1
    assert stderr.getvalue().startswith("\033[1;31merror:\033[0m ")
    assert capsys.readouterr().out == ""


def test_the_error_prefix_obeys_the_mode_the_command_was_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One decision: ``--color never`` reaches the failure as well as the output."""
    stderr = TerminalStream()
    monkeypatch.setattr(sys, "stderr", stderr)

    arguments = ["validate", "--manifest", str(tmp_path / "absent.json"), "--color", "never"]
    assert main(arguments) == 1
    assert stderr.getvalue().startswith("error: ")


def test_a_command_with_no_color_flag_still_reports_a_failure_in_color(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``merge`` writes machine output and takes no ``--color``; its errors are prose."""
    stderr = TerminalStream()
    monkeypatch.setattr(sys, "stderr", stderr)

    assert main(["merge", str(tmp_path)]) == 1
    assert stderr.getvalue().startswith("\033[1;31merror:\033[0m ")


def test_a_missing_manifest_is_reported_and_exits_non_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status = main(["validate", "--manifest", str(tmp_path / "absent.json")])

    assert status == 1
    assert "cannot read the manifest at" in capsys.readouterr().err


def test_version_banner_shape() -> None:
    assert re.fullmatch(r"tfschema version \S+ \w+/\S+", version_banner())


def test_version_flag_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])

    assert exit_info.value.code == 0
    assert capsys.readouterr().out.startswith("tfschema version ")


def test_no_subcommand_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main([])
    assert exit_info.value.code == 2


def test_lenses_prints_the_pins_the_container_build_needs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The lens versions live in one file, and this is how everything else reads them."""
    assert main(["lenses", "--manifest", MANIFEST]) == 0

    lines = capsys.readouterr().out.strip().splitlines()
    assert [line.split("\t") for line in lines] == [["1.17", "1.17.2"], ["1.7", "1.7.5"]]


def test_an_unknown_provider_is_reported_rather_than_traced(
    capsys: pytest.CaptureFixture[str],
) -> None:
    status = main(
        ["diff", "google", "1.0.0", "2.0.0", "--manifest", MANIFEST, "--no-eligibility-check"]
    )

    assert status == 1
    assert "no provider named 'google'" in capsys.readouterr().err


def test_naming_one_version_without_the_lens_axis_is_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    status = main(["diff", "random", "3.9.1", "--manifest", MANIFEST])

    assert status == 1
    assert "name two versions, or one version with --across-lenses" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (["3.8.0", "3.9.1", "--across-lenses", "1.7", "1.17"], "compares one version"),
        (["3.9.1", "--across-lenses", "1.7", "1.17", "--lens", "1.7"], "has no meaning"),
        (["3.9.1", "--across-lenses", "1.7", "1.7"], "two different Terraform versions"),
    ],
)
def test_contradictory_axis_arguments_are_refused(
    arguments: list[str], expected: str, capsys: pytest.CaptureFixture[str]
) -> None:
    status = main(["diff", "random", *arguments, "--manifest", MANIFEST, "--no-eligibility-check"])

    assert status == 1
    assert expected in capsys.readouterr().err


def test_split_and_merge_round_trip_through_the_command_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The plumbing pair, which is also the oracle proving a split loses nothing."""
    out = tmp_path / "tree"
    status = main(
        [
            "split",
            str(FIXTURES / "random-3.9.1.json"),
            "--out",
            str(out),
            "--provider-version",
            "3.9.1",
            "--terraform-version",
            "1.17.2",
        ]
    )
    assert status == 0
    assert "objects in" in capsys.readouterr().out

    assert main(["merge", str(out)]) == 0
    rebuilt = json.loads(capsys.readouterr().out)
    original = json.loads((FIXTURES / "random-3.9.1.json").read_text(encoding="utf-8"))
    assert rebuilt == original


def test_merging_something_that_is_not_an_export_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status = main(["merge", str(tmp_path)])

    assert status == 1
    assert "_meta.json" in capsys.readouterr().err


def test_lint_commits_reads_a_message_from_a_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    message = tmp_path / "COMMIT_EDITMSG"
    message.write_text("feat(tooling): add the thing\n", encoding="utf-8")
    assert main(["lint-commits", "--message-file", str(message)]) == 0

    message.write_text("Nope.\n# a comment git would append\n", encoding="utf-8")
    assert main(["lint-commits", "--message-file", str(message)]) == 1
    # A lint finding is the report this subcommand was asked for, not a failure to
    # run, so it stays on standard output; only a raised error goes to stderr.
    assert "not a conventional commit" in capsys.readouterr().out


def test_a_full_address_needs_no_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command line said everything: a provider address and an exact version.

    The run gets as far as wanting a Terraform to execute, which it can only do if
    the scope resolved with nothing declared. Which obstacle it meets there — no tenv
    on PATH, or a work root that cannot execute — depends on the machine, so the
    assertions are that it failed *past* resolution and not during it.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))

    status = main(
        [
            "diff",
            "hashicorp/random",
            "3.8.0",
            "3.9.1",
            "--lens",
            "1.17.2",
            "--no-eligibility-check",
            "--work-root",
            str(tmp_path / "work"),
        ]
    )
    captured = capsys.readouterr()
    output = captured.out + captured.err

    assert status == 1
    assert "manifest" not in output, output
    assert "no provider named" not in output, output
    assert "tenv" in captured.err or "work root" in captured.err, output


def test_a_short_name_without_a_manifest_says_how_to_ask(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    status = main(["diff", "random", "3.8.0", "3.9.1", "--lens", "1.17.2"])

    assert status == 1
    assert "name it in full, for example hashicorp/random" in capsys.readouterr().err


def test_no_lens_and_no_manifest_asks_for_a_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    status = main(["diff", "hashicorp/random", "3.8.0", "3.9.1"])

    assert status == 1
    assert "name one with --lens" in capsys.readouterr().err


def test_a_label_needs_a_manifest_to_resolve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """1.17 is a label, and only a manifest knows which patch it stands for."""
    monkeypatch.chdir(tmp_path)

    status = main(["diff", "hashicorp/random", "3.8.0", "3.9.1", "--lens", "1.17"])

    assert status == 1
    assert "no patch to resolve to" in capsys.readouterr().err


def test_a_manifest_named_explicitly_must_exist(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Absent by default is a state of the world; absent when asked for is a mistake."""
    status = main(
        [
            "diff",
            "hashicorp/random",
            "3.8.0",
            "3.9.1",
            "--lens",
            "1.17.2",
            "--manifest",
            str(tmp_path / "absent.json"),
        ]
    )

    assert status == 1
    assert "cannot read the manifest at" in capsys.readouterr().err


def test_the_declared_short_names_still_work(capsys: pytest.CaptureFixture[str]) -> None:
    """The manifest is a convenience that keeps working, not a thing now bypassed."""
    status = main(["diff", "google", "1.0.0", "2.0.0", "--manifest", MANIFEST])

    assert status == 1
    output = capsys.readouterr().err
    assert "no provider named 'google' in the manifest" in output
    assert "aws" in output


def diff_help(capsys: pytest.CaptureFixture[str]) -> str:
    """What ``tfschema diff --help`` prints, with any color stripped."""
    with pytest.raises(SystemExit):
        main(["diff", "--help"])
    return re.sub(r"\033\[[0-9;]*m", "", capsys.readouterr().out)


def test_every_format_the_parser_offers_is_one_the_dispatch_can_render(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``--format``'s choices and the renderer table are the same table.

    Both are built from :data:`FORMATS`, and this is what proves it rather than
    assuming it: a format argparse accepts but nothing renders would be a crash on a
    documented flag.
    """
    offered = re.search(r"--format \{([^}]+)\}", diff_help(capsys))
    assert offered is not None, "--format no longer lists its choices"
    assert offered.group(1).split(",") == list(FORMATS)
    assert all(callable(FORMATS[name].write) for name in FORMATS)
    assert DEFAULT_FORMAT in FORMATS


def test_the_format_help_lists_the_clauses_in_the_order_it_offers_them(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Insertion order decides both, so a reader meets them in the order they appear."""
    help_text = diff_help(capsys)
    positions = [help_text.index(f"{name}: ") for name in FORMATS]
    assert positions == sorted(positions)


def test_an_unknown_format_is_refused_rather_than_rendered_as_something_else() -> None:
    """The chain this replaced had an ``else`` that meant summary."""
    with pytest.raises(DiffError, match="unknown output format 'markdown'"):
        format_named("markdown")
