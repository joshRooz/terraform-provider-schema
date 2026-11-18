"""The tenv seam: how a lens is selected, and what happens when tenv is absent.

Nothing here installs anything. What is worth asserting is the contract: the version
travels in the environment of each subprocess rather than being chosen globally,
because that is what lets one run read several lenses.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from tfschema import tenv
from tfschema.scope import Lens


def test_the_root_defaults_inside_the_work_root() -> None:
    """One setting governs everything that has to live on an executable filesystem."""
    assert tenv.root(Path("/work")) == Path("/work/tenv")


def test_the_root_is_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(tenv.TENV_ROOT_VARIABLE, "/opt/tenv")
    assert tenv.root(Path("/work")) == Path("/opt/tenv")


def test_a_version_is_invoked_by_its_own_path() -> None:
    """Measured against tenv 4.16.9: a tarball install leaves no bin/ shim at all."""
    assert tenv.binary_for(Path("/work/tenv"), Lens.parse("1.7.5")) == Path(
        "/work/tenv/Terraform/1.7.5/terraform"
    )


def test_a_missing_tenv_says_how_to_get_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _: None)

    with pytest.raises(tenv.TenvError, match=re.escape("scripts/fetch-tenv.sh")):
        tenv.executable()


def test_the_lens_travels_in_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Selected per subprocess, which is what allows two lenses in one run.

    It is also why ``TFENV_TERRAFORM_VERSION`` is used rather than a version file:
    the variable is first in tenv's detection order, and this repository has a
    ``.tool-versions``, which tenv would otherwise read.
    """
    installed: list[str] = []

    def record(lens: Lens, tenv_root: Path) -> None:
        installed.append(str(lens.version))

    monkeypatch.setattr(tenv, "install", record)

    terraform = tenv.terraform_for(Lens.parse("1.7.5"), Path("/work"))

    assert installed == ["1.7.5"]
    assert terraform.binary == Path("/work/tenv/Terraform/1.7.5/terraform")
    assert terraform.environment[tenv.VERSION_VARIABLE] == "1.7.5"
    assert terraform.environment[tenv.AUTO_INSTALL_VARIABLE] == "true"
    assert terraform.environment[tenv.TENV_ROOT_VARIABLE] == "/work/tenv"


def test_two_lenses_do_not_share_a_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    def skip(lens: Lens, tenv_root: Path) -> None:
        return None

    monkeypatch.setattr(tenv, "install", skip)

    older = tenv.terraform_for(Lens.parse("1.7.5"), Path("/work"))
    newer = tenv.terraform_for(Lens.parse("1.17.2"), Path("/work"))

    assert older.environment[tenv.VERSION_VARIABLE] == "1.7.5"
    assert newer.environment[tenv.VERSION_VARIABLE] == "1.17.2"
    assert older.binary != newer.binary
