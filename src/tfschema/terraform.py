"""The one place Terraform is invoked, and the one place its workspace lives.

The configuration is generated per run into a temporary directory. Writing it with
a JSON encoder removes the quoting risk of assembling HashiCorp Configuration
Language by hand, keeps provider downloads, lock files and plugin directories out
of the repository entirely, and makes each run hermetic with cleanup on exit.

``terraform version -json`` is treated as the authority on three facts a run
must verify rather than assume: which Terraform is running, which platform it
believes it is on, and which provider version the constraint actually resolved to.

One environmental trap is encoded here because it costs an hour to diagnose. A
Terraform working directory on a filesystem mounted ``noexec`` passes ``init``,
including checksum verification, and then fails to launch the provider with nothing
but ``permission denied``: the plugin is a downloaded executable. The work root is
therefore configuration, and it is checked for executability before anything is
downloaded.

Every Terraform invocation goes through :mod:`tfschema.process`. That check is the
one direct subprocess call left in the package, and deliberately so: it launches a
two-line script this module just wrote in order to learn something about the
filesystem, and it needs the exit status and a bare ``PermissionError`` told apart,
which is the opposite of what a seam that turns both into one error is for.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from tfschema.errors import TfschemaError
from tfschema.jsonread import require_mapping
from tfschema.process import run
from tfschema.semver import Version, parse_at

#: Overridable because the right answer is site-specific: the system temporary
#: directory is mounted ``noexec`` on many hardened hosts and in this project's own
#: development container.
WORK_ROOT_VARIABLE = "TFSCHEMA_WORK_ROOT"

_CONFIGURATION_FILENAME = "main.tf.json"
_PROBE_FILENAME = ".tfschema-exec-probe"


class TerraformError(TfschemaError, RuntimeError):
    """Terraform could not be run, or did not do what was asked of it."""


@dataclass(frozen=True)
class Report:
    """What ``terraform version -json`` says about a working directory."""

    terraform_version: Version
    platform: str
    #: Fully qualified provider address to the version the constraint resolved to.
    provider_selections: dict[str, Version]


class SchemaGenerator(Protocol):
    """What materializing a side needs from Terraform.

    Declared as a protocol so that materializing can be tested against a fake that
    returns a fixture, rather than against a 168 megabyte provider download. The real
    implementation below is the only thing that runs a subprocess.
    """

    def report(self, directory: Path | None = None) -> Report:
        """Terraform's own account of itself and of a working directory."""
        ...

    def init(self, directory: Path) -> None:
        """Download and verify the provider the configuration asks for."""
        ...

    def providers_schema(self, directory: Path, destination: Path) -> None:
        """Write the schema document to ``destination``."""
        ...


class Terraform:
    """One Terraform binary, which is one lens.

    The plugin cache is set through the environment because that is the only place
    Terraform reads it from without a command line configuration file. Terraform
    keys the cache by provider, version and platform itself, so one directory serves
    every provider and every lens.
    """

    def __init__(
        self,
        binary: Path,
        *,
        plugin_cache: Path | None = None,
        timeout: float = 1800.0,
        environment: Mapping[str, str] | None = None,
    ) -> None:
        self.binary = binary
        self._plugin_cache = plugin_cache
        self._timeout = timeout
        #: Extra variables for every invocation. This is how a version manager
        #: selects which Terraform the one shim on disk should actually run, which
        #: must be per subprocess so that several lenses can be read in one run.
        self._environment = dict(environment or {})

    @property
    def environment(self) -> Mapping[str, str]:
        """The extra variables every invocation carries, which select the lens."""
        return dict(self._environment)

    def report(self, directory: Path | None = None) -> Report:
        """Read the binary's own account of itself and of a working directory."""
        document = json.loads(self._run(["version", "-json"], directory))
        return parse_report(document)

    def init(self, directory: Path) -> None:
        """Download and verify the provider. Terraform checks the checksums itself."""
        self._run(["init", "-no-color", "-input=false"], directory)

    def providers_schema(self, directory: Path, destination: Path) -> None:
        """Write the schema document to ``destination``.

        Never into its final resting place, and never through a pipe into the file it
        is replacing. :mod:`tfschema.materialize` holds the validation ladder and the
        account of what that shortcut costs.
        """
        document = self._run(["providers", "schema", "-json"], directory)
        destination.write_text(document, encoding="utf-8", newline="\n")

    def _run(self, arguments: list[str], directory: Path | None) -> str:
        # The working directory is named explicitly even when the caller did not name
        # one, because it is in the failure message: which directory Terraform was
        # standing in is most of the diagnosis when init or a schema dump refuses.
        return run(
            [str(self.binary), *arguments],
            cwd=directory or Path.cwd(),
            env=_environment(self._plugin_cache, self._environment),
            timeout=self._timeout,
            error=TerraformError,
        )


def _environment(plugin_cache: Path | None, extra: Mapping[str, str]) -> dict[str, str]:
    """Terraform's environment, with interactivity and telemetry turned off."""
    environment = dict(os.environ)
    environment["TF_IN_AUTOMATION"] = "1"
    environment["TF_INPUT"] = "0"
    environment["CHECKPOINT_DISABLE"] = "1"
    if plugin_cache is not None:
        environment["TF_PLUGIN_CACHE_DIR"] = str(plugin_cache)
    environment.update(extra)
    return environment


def parse_report(document: object) -> Report:
    """Read ``terraform version -json``.

    Public because materializing a side verifies three facts from it and they are
    worth testing without a subprocess: which Terraform is running, which platform it
    believes it is on, and which provider version the constraint actually resolved to.
    """
    root = require_mapping(document, "terraform version -json")
    terraform_version = root.get("terraform_version")
    reported_platform = root.get("platform")
    if not isinstance(terraform_version, str) or not isinstance(reported_platform, str):
        raise TerraformError(f"terraform version -json is not what was expected: {root!r}")

    selections: dict[str, Version] = {}
    for address, text in require_mapping(
        root.get("provider_selections") or {}, "provider_selections"
    ).items():
        if not isinstance(text, str):
            raise TerraformError(f"provider_selections[{address!r}] is not a version: {text!r}")
        selections[address] = _version(text, f"provider_selections[{address!r}]")

    return Report(
        terraform_version=_version(terraform_version, "terraform_version"),
        platform=reported_platform,
        provider_selections=selections,
    )


def _version(text: str, where: str) -> Version:
    return parse_at(text, where, TerraformError)


def default_work_root(base: Path | None = None) -> Path:
    """Where working directories and installed Terraform versions live.

    Under the current directory by default, and ignored by git, because that is
    somewhere writable and executable whereas the system temporary directory is
    frequently neither. The container sets the variable instead.
    """
    override = os.environ.get(WORK_ROOT_VARIABLE)
    return Path(override) if override else (base or Path.cwd()) / ".tfschema-work"


def plugin_cache(root: Path) -> Path:
    """Where downloaded providers are kept between runs."""
    return root / "plugin-cache"


@contextmanager
def workspace(root: Path, source: str, version: Version) -> Iterator[Path]:
    """A hermetic Terraform working directory, removed on the way out.

    One workspace serves every lens for a given provider version, which is the point.
    A provider binary depends on the provider version alone, and the expensive part
    of materializing a side is unpacking that provider into the working directory:
    706 megabytes for AWS, about eleven seconds, cold or warm. A dump by an older
    Terraform against a directory a newer one initialized was verified byte-identical
    to one that older Terraform initialized itself, so the loop nests provider version
    outside and lens inside.
    """
    require_executable(root)
    plugin_cache(root).mkdir(parents=True, exist_ok=True)

    directory = Path(tempfile.mkdtemp(prefix="workspace-", dir=root))
    try:
        _write_configuration(directory, source, version)
        yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def _write_configuration(directory: Path, source: str, version: Version) -> None:
    configuration = {
        "terraform": {"required_providers": {"this": {"source": source, "version": str(version)}}}
    }
    text = json.dumps(configuration, indent=2, sort_keys=True) + "\n"
    (directory / _CONFIGURATION_FILENAME).write_text(text, encoding="utf-8", newline="\n")


def require_executable(root: Path) -> None:
    """Refuse a work root that cannot launch a program, before anything is downloaded.

    ``terraform init`` would succeed on such a root and the provider would then fail
    with a bare permission error, which names neither the cause nor the remedy.
    """
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise TerraformError(f"cannot create the work root {root}: {error}") from error

    probe = root / _PROBE_FILENAME
    try:
        probe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8", newline="\n")
        probe.chmod(0o755)
        completed = subprocess.run(  # noqa: S603 - a script this function just wrote
            [str(probe)], capture_output=True, check=False, timeout=30.0
        )
    except PermissionError as error:
        raise TerraformError(_noexec_message(root)) from error
    except (OSError, subprocess.SubprocessError) as error:
        raise TerraformError(f"cannot test the work root {root} for execution: {error}") from error
    finally:
        probe.unlink(missing_ok=True)

    if completed.returncode != 0:
        raise TerraformError(_noexec_message(root))


def _noexec_message(root: Path) -> str:
    return (
        f"the work root {root} cannot execute programs, which usually means its filesystem "
        "is mounted noexec. A provider plugin is a downloaded executable, so terraform "
        "init would succeed there and the plugin would then fail to launch with a bare "
        f"permission error. Set {WORK_ROOT_VARIABLE} to a directory on an executable "
        "filesystem."
    )
