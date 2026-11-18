"""The Terraform seam: reading its own account of itself, and refusing a noexec root."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tfschema.semver import Version
from tfschema.terraform import (
    WORK_ROOT_VARIABLE,
    Terraform,
    TerraformError,
    default_work_root,
    parse_report,
    require_executable,
    workspace,
)

TERRAFORM = Path("/usr/local/bin/terraform")


def test_reads_terraform_version_and_platform() -> None:
    result = parse_report(
        {
            "terraform_version": "1.17.2",
            "platform": "linux_amd64",
            "provider_selections": {"registry.terraform.io/hashicorp/aws": "6.73.0"},
            "terraform_outdated": False,
        }
    )

    assert result.terraform_version == Version.parse("1.17.2")
    assert result.platform == "linux_amd64"
    assert result.provider_selections == {
        "registry.terraform.io/hashicorp/aws": Version.parse("6.73.0")
    }


@pytest.mark.parametrize(
    "document",
    [
        {},
        {"terraform_version": "1.17.2"},
        {"terraform_version": 117, "platform": "linux_amd64"},
        {"terraform_version": "1.17.2", "platform": "linux_amd64", "provider_selections": {"a": 1}},
    ],
)
def test_an_unexpected_version_report_is_a_loud_failure(document: dict[str, object]) -> None:
    with pytest.raises(TerraformError):
        parse_report(document)


def test_a_missing_binary_is_reported_with_the_command() -> None:
    with pytest.raises(TerraformError, match="cannot run"):
        Terraform(Path("/nonexistent/terraform")).report()


def test_a_failing_command_carries_terraforms_own_message(tmp_path: Path) -> None:
    if not TERRAFORM.is_file():
        pytest.skip("no terraform binary on this host")
    # A configuration that was never initialized: Terraform exits non-zero and says
    # to run init, and that message is what a maintainer needs to see.
    (tmp_path / "main.tf.json").write_text(
        '{"terraform":{"required_providers":{"this":{"source":"hashicorp/random"}}}}',
        encoding="utf-8",
    )

    with pytest.raises(TerraformError, match="terraform init"):
        Terraform(TERRAFORM).providers_schema(tmp_path, tmp_path / "schema.json")


def test_the_real_binary_reports_itself() -> None:
    """Exercises the subprocess path without launching a provider plugin."""
    if not TERRAFORM.is_file():
        pytest.skip("no terraform binary on this host")
    report = Terraform(TERRAFORM).report()
    assert report.terraform_version.major == 1
    assert "_" in report.platform


def test_the_work_root_is_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(WORK_ROOT_VARIABLE, raising=False)
    assert default_work_root(Path("/repo")) == Path("/repo/.tfschema-work")

    monkeypatch.setenv(WORK_ROOT_VARIABLE, "/mnt/fast")
    assert default_work_root(Path("/repo")) == Path("/mnt/fast")

    # The container sets the variable; a bare invocation gets the current directory.
    monkeypatch.delenv(WORK_ROOT_VARIABLE)
    assert default_work_root() == Path.cwd() / ".tfschema-work"


def test_a_lens_is_selected_through_the_environment() -> None:
    """A version manager puts one shim on disk, so the version travels per subprocess.

    This is what allows two lenses in one run, and it is why the selection is not a
    global "use this version" step.
    """
    terraform = Terraform(Path("/nonexistent/terraform"), environment={"TFENV_X": "1.7.5"})
    with pytest.raises(TerraformError, match="cannot run"):
        terraform.report()


def test_an_executable_root_is_accepted(executable_root: Path) -> None:
    require_executable(executable_root)


def test_a_noexec_root_is_explained(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The bare permission error names neither the cause nor the remedy, so this does."""

    def refuse(*_: object, **__: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(subprocess, "run", refuse)

    with pytest.raises(TerraformError, match="noexec"):
        require_executable(tmp_path)


def test_a_workspace_is_hermetic_and_removed(executable_root: Path) -> None:
    with workspace(executable_root, "hashicorp/random", Version.parse("3.9.1")) as directory:
        configuration = (directory / "main.tf.json").read_text(encoding="utf-8")
        assert '"hashicorp/random"' in configuration
        assert '"3.9.1"' in configuration
        kept = directory
    assert not kept.exists()
