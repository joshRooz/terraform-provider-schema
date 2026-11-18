"""Terraform versions, managed by ``tenv``.

A lens is an exact Terraform patch, and the tool reads several lenses in a single
run, so what is needed is not "the Terraform on PATH" but any number of exact
versions, installed on demand and selected per subprocess.

``tenv`` is the right tool for that and is stronger than fetching the archives by
hand. Its default ``TENV_VALIDATION=signature`` verifies the SHA256 sum *and* the
HashiCorp PGP signature over ``SHA256SUMS``, using a Go implementation built into the
binary, so no ``gpg`` is needed on the host. Downloading the sums file alongside the
archive and checking one against the other, which is what this project did before,
verifies only that the download was not corrupted.

Each installed version is invoked by its own path, ``${TENV_ROOT}/Terraform/<version>/
terraform``. The shim tenv's documentation describes is not an option here: it is
placed by the ``.deb`` and ``.rpm`` packages, and a tarball install — which is what
``scripts/fetch-tenv.sh`` and the container image both do — leaves ``${TENV_ROOT}/bin``
absent entirely, measured against tenv 4.16.9.

Nothing here verifies that the right Terraform came back, because the caller already
does: a materialized side is refused unless ``terraform version -json`` reports the
version the lens asked for. So if a future tenv moves this directory, the failure is
a loud one naming both versions rather than a silently wrong answer.

``TFENV_TERRAFORM_VERSION`` is set alongside it anyway. Invoking the binary directly
makes it redundant, but it costs nothing and means a future switch to the shim needs
no other change. It is first in tenv's detection order, which matters here: tenv also
reads ``.tool-versions``, and this repository has one.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from tfschema.errors import TfschemaError
from tfschema.process import run
from tfschema.scope import Lens
from tfschema.terraform import Terraform

#: Where tenv keeps its installed versions. Defaulted inside the work root so that
#: one setting governs everything that must live on an executable filesystem: an
#: installed Terraform is a program, and so is the provider plugin it launches.
TENV_ROOT_VARIABLE = "TENV_ROOT"

#: Set so that a lens nobody declared installs itself on first use, which is the
#: whole of ``--lens`` accepting an arbitrary version.
AUTO_INSTALL_VARIABLE = "TENV_AUTO_INSTALL"

#: The variable tenv reads first when deciding which Terraform to run.
VERSION_VARIABLE = "TFENV_TERRAFORM_VERSION"

_EXECUTABLE = "tenv"

#: Generous, because this is a download of a Terraform release and its signature
#: over whatever link the host has.
_TIMEOUT = 600.0


class TenvError(TfschemaError, RuntimeError):
    """tenv is missing, or could not install the Terraform a lens asks for."""


def root(work_root: Path) -> Path:
    """Where tenv installs Terraform, honoring ``TENV_ROOT`` when it is set."""
    override = os.environ.get(TENV_ROOT_VARIABLE)
    return Path(override) if override else work_root / "tenv"


def binary_for(tenv_root: Path, lens: Lens) -> Path:
    """Where tenv installs one Terraform version.

    Keyed by the exact patch, which is what a lens is: 1.16.4 and 1.17.2 were
    measured byte-identical for one provider, but 1.7.5 sees 36% less of AWS than
    1.17.2 does, so the patch is not a detail that can be rounded off.
    """
    return tenv_root / "Terraform" / str(lens.version) / "terraform"


def executable() -> Path:
    """The ``tenv`` binary, or an error naming how to install it."""
    found = shutil.which(_EXECUTABLE)
    if found is None:
        raise TenvError(
            "tenv is not on PATH. It manages the Terraform version each lens reads "
            "through; install it with scripts/fetch-tenv.sh, or use the container "
            "image, which already has it"
        )
    return Path(found)


def terraform_for(lens: Lens, work_root: Path, *, plugin_cache: Path | None = None) -> Terraform:
    """A Terraform fixed to one lens, installing that version if it is absent.

    Several of these can be used in one run without interfering, because each one
    holds its own binary and its own environment. That is what lets a matrix of
    lenses be read from a single initialized working directory.
    """
    tenv_root = root(work_root)
    install(lens, tenv_root)
    return Terraform(
        binary_for(tenv_root, lens),
        plugin_cache=plugin_cache,
        environment={
            TENV_ROOT_VARIABLE: str(tenv_root),
            VERSION_VARIABLE: str(lens.version),
            AUTO_INSTALL_VARIABLE: "true",
        },
    )


def install(lens: Lens, tenv_root: Path) -> None:
    """Install one Terraform version, or do nothing if tenv already has it.

    ``tenv tf install`` is idempotent, so this is also how a container pre-warms the
    declared lenses at build time.

    No working directory is named: an install reads nothing from where it was
    started, and naming one would only put an irrelevant path in the failure message.
    """
    run(
        [str(executable()), "tf", "install", str(lens.version)],
        env=_environment(tenv_root),
        timeout=_TIMEOUT,
        error=TenvError,
    )


def _environment(tenv_root: Path) -> dict[str, str]:
    environment = dict(os.environ)
    environment[TENV_ROOT_VARIABLE] = str(tenv_root)
    environment[AUTO_INSTALL_VARIABLE] = "true"
    # Warnings and errors only. tenv's default log level is already warn; being
    # explicit keeps tenv's own chatter out of the tool's output.
    environment.setdefault("TENV_LOG", "warn")
    return environment
