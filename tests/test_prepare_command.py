"""The ``prepare`` command: the work root is checked, then every declared lens installs.

Nothing is installed here. tenv is reached through ``tenv.install``, which is where
the subprocess lives, so that one function is the thing monkeypatched — the narrowest
seam that keeps these runs offline, since the command layer has none of its own yet.
The executability probe is left real, because it is half of what this command is for,
and that is why these tests run in a work root the repository volume provides rather
than under the system temporary directory.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tfschema import tenv
from tfschema.cli import main
from tfschema.scope import Lens

from .conftest import REPOSITORY_ROOT

MANIFEST = str(REPOSITORY_ROOT / "providers.json")


def record_installs(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Each lens tenv was asked for, and the root it was asked to install it into."""
    installed: list[tuple[str, str]] = []

    def install(lens: Lens, tenv_root: Path) -> None:
        installed.append((str(lens.version), str(tenv_root)))

    monkeypatch.setattr(tenv, "install", install)
    return installed


def test_prepare_installs_every_declared_lens(
    executable_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exactly the set ``lenses`` prints and a bare ``diff`` compares through."""
    monkeypatch.delenv(tenv.TENV_ROOT_VARIABLE, raising=False)
    installed = record_installs(monkeypatch)

    status = main(["prepare", "--manifest", MANIFEST, "--work-root", str(executable_root)])

    tenv_root = executable_root / "tenv"
    assert status == 0
    assert capsys.readouterr().out == (
        "lens 1.17: terraform 1.17.2 ready\n"
        "lens 1.7: terraform 1.7.5 ready\n"
        f"2 lens(es) installed under {tenv_root}\n"
    )
    assert installed == [("1.17.2", str(tenv_root)), ("1.7.5", str(tenv_root))]


def test_prepare_paints_each_lens_it_made_ready_and_dims_the_count(
    executable_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A status line is what this command exists to print, so it gets the palette."""
    monkeypatch.delenv(tenv.TENV_ROOT_VARIABLE, raising=False)
    record_installs(monkeypatch)

    arguments = ["prepare", "--manifest", MANIFEST, "--work-root", str(executable_root)]
    assert main([*arguments, "--color", "always"]) == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "\033[32mlens 1.17: terraform 1.17.2 ready\033[0m"
    assert lines[-1].startswith("\033[2m2 lens(es) installed under ")


def test_the_tenv_root_is_configuration(
    executable_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A shared root is how a container volume is warmed once and reused."""
    shared = tmp_path / "shared-tenv"
    monkeypatch.setenv(tenv.TENV_ROOT_VARIABLE, str(shared))
    installed = record_installs(monkeypatch)

    status = main(["prepare", "--manifest", MANIFEST, "--work-root", str(executable_root)])

    assert status == 0
    assert capsys.readouterr().out.endswith(f"2 lens(es) installed under {shared}\n")
    assert [root for _, root in installed] == [str(shared), str(shared)]


def test_the_work_root_is_created_and_tested_for_execution(
    executable_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Where the error that otherwise costs an hour to diagnose is meant to appear."""
    monkeypatch.delenv(tenv.TENV_ROOT_VARIABLE, raising=False)
    record_installs(monkeypatch)
    root = executable_root / "absent" / "work"

    status = main(["prepare", "--manifest", MANIFEST, "--work-root", str(root)])
    capsys.readouterr()

    assert status == 0
    assert root.is_dir()
    assert not (root / ".tfschema-exec-probe").exists(), "the probe must not be left behind"


def test_a_work_root_that_cannot_be_created_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    occupied = tmp_path / "not-a-directory"
    occupied.write_text("", encoding="utf-8")
    record_installs(monkeypatch)

    status = main(["prepare", "--manifest", MANIFEST, "--work-root", str(occupied / "work")])

    assert status == 1
    assert f"cannot create the work root {occupied / 'work'}" in capsys.readouterr().err


def test_a_missing_tenv_says_how_to_get_one(
    executable_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nothing is patched over tenv here: this is the error a bare machine gives."""
    monkeypatch.setenv("PATH", str(executable_root))

    status = main(["prepare", "--manifest", MANIFEST, "--work-root", str(executable_root)])
    captured = capsys.readouterr()

    assert status == 1
    assert "tenv is not on PATH" in captured.err
    assert "scripts/fetch-tenv.sh" in captured.err
    assert "terraform 1.17.2 ready" not in captured.out, "nothing is ready when nothing installed"


def test_a_manifest_named_explicitly_must_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The manifest is read first, so a mistake there costs no probe and no install."""
    record_installs(monkeypatch)
    absent = tmp_path / "absent.json"

    status = main(
        ["prepare", "--manifest", str(absent), "--work-root", str(tmp_path / "never-made")]
    )

    assert status == 1
    assert f"cannot read the manifest at {absent}" in capsys.readouterr().err
    assert not (tmp_path / "never-made").exists()


def test_with_nothing_declared_there_is_nothing_to_prepare(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``prepare`` is about the manifest itself, so for it an absent one is an error."""
    monkeypatch.chdir(tmp_path)
    record_installs(monkeypatch)

    status = main(["prepare"])

    assert status == 1
    assert "cannot read the manifest at providers.json" in capsys.readouterr().err


def test_an_invalid_manifest_is_reported_and_exits_non_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = tmp_path / "providers.json"
    manifest.write_text('{"layout_version": 7}', encoding="utf-8")
    record_installs(monkeypatch)

    status = main(["prepare", "--manifest", str(manifest)])

    assert status == 1
    assert capsys.readouterr().err.startswith("error: ")
