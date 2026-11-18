"""Which version this tool reports itself as, and what it falls back to.

``tool_version`` answers from three places in order — the installed package, the
newest release tag, then ``dev`` — and only the last of those can be observed without
arranging either an installation or a tagged clone, so the other two are arranged
here. Two things are patched: the package lookup, which the module calls directly,
and ``subprocess.run``, which is what :mod:`tfschema.process` calls on its behalf and
therefore the lowest point at which a fake git can stand in.
"""

from __future__ import annotations

import subprocess
from importlib import metadata

import pytest

from tfschema import release

#: What the module asks git for. Pinned as a tuple so a changed argument list is a
#: failure here rather than a version string nobody notices is wrong.
DESCRIBE = ["git", "describe", "--tags", "--dirty", "--match", "v[0-9]*"]


def fake_git(
    monkeypatch: pytest.MonkeyPatch,
    *,
    returncode: int = 0,
    stdout: str = "",
    error: Exception | None = None,
) -> list[list[str]]:
    """Stand in for ``git describe``, recording each command it was asked to run.

    Patched on the ``subprocess`` module itself, because that is where the subprocess
    seam looks the function up, and patching there asserts the whole path the release
    module actually takes: a failure it must swallow is raised by the seam, not by
    ``subprocess``, and still has to come back as ``dev``.
    """
    commands: list[list[str]] = []

    def run(command: list[str], **keywords: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        if error is not None:
            raise error
        return subprocess.CompletedProcess(
            args=command, returncode=returncode, stdout=stdout, stderr=""
        )

    monkeypatch.setattr(subprocess, "run", run)
    return commands


def not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The state of a clone run from source, which is how the tests run themselves."""

    def absent(name: str) -> str:
        raise metadata.PackageNotFoundError(name)

    monkeypatch.setattr(metadata, "version", absent)


def test_the_installed_package_version_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    """How the container runs, where there is no git to ask in the first place."""
    monkeypatch.setattr(metadata, "version", lambda _name: "1.4.2")
    commands = fake_git(monkeypatch, stdout="v9.9.9\n")

    assert release.tool_version() == "1.4.2"
    assert commands == [], "an installed version must not cost a subprocess"


def test_the_tag_shape_is_matched_rather_than_assumed(monkeypatch: pytest.MonkeyPatch) -> None:
    """``--always`` is deliberately absent: a bare commit hash is not a version."""
    not_installed(monkeypatch)
    commands = fake_git(monkeypatch, stdout="v1.2.3\n")

    assert release.tool_version() == "1.2.3"
    assert commands == [DESCRIBE]


@pytest.mark.parametrize(
    ("returncode", "stdout", "expected"),
    [
        (0, "v1.2.3\n", "1.2.3"),
        (0, "v1.2.3-4-gdeadbee\n", "1.2.3-4-gdeadbee"),
        (0, "v1.2.3-dirty\n", "1.2.3-dirty"),
        (0, "1.2.3\n", "1.2.3"),
        (0, "vv1.2.3\n", "v1.2.3"),
        (0, "   v1.2.3  \n", "1.2.3"),
        (0, "\n", "dev"),
        (0, "", "dev"),
        (128, "", "dev"),
        (128, "v1.2.3\n", "dev"),
    ],
    ids=[
        "a release tag loses its v",
        "commits since the tag are kept",
        "a dirty tree is kept",
        "a tag with no v is unchanged",
        "only one leading v is stripped",
        "surrounding whitespace is stripped",
        "an empty line is no version",
        "no output at all is no version",
        "a clone with no tags",
        "a non-zero status beats any output",
    ],
)
def test_what_git_describe_is_read_as(
    monkeypatch: pytest.MonkeyPatch, returncode: int, stdout: str, expected: str
) -> None:
    not_installed(monkeypatch)
    fake_git(monkeypatch, returncode=returncode, stdout=stdout)

    assert release.tool_version() == expected


@pytest.mark.parametrize(
    "error",
    [
        OSError("no such file or directory: git"),
        subprocess.TimeoutExpired(cmd="git", timeout=5.0),
        subprocess.SubprocessError("something went wrong"),
    ],
    ids=["git is not installed", "git did not answer in time", "the subprocess failed"],
)
def test_a_git_that_cannot_run_is_not_an_error(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """Reporting a version is never worth failing a run over."""
    not_installed(monkeypatch)
    fake_git(monkeypatch, error=error)

    assert release.tool_version() == "dev"
