"""Where an outside program is run, and the one wording for its failure.

Three callers run an outside program: Terraform, the version manager that installs
Terraform, and git, when the tool is working out which version of itself is running.
Each had its own copy of the same six keyword arguments and its own spelling of the
same two sentences, which is three places for a timeout to go missing and two
sentences a reader has to recognize as one.

Centralizing the call does not centralize the error vocabulary. Every caller passes
the exception type its own module owns, so a Terraform that will not run is still a
:class:`tfschema.terraform.TerraformError` and a tenv that will not install is still
a :class:`tfschema.tenv.TenvError`.

Standard error is preferred for the detail, because a tool that explains itself does
so there; standard output is the fallback for the ones that do not. The program's own
path is left out of the message: it is an absolute path into an installed toolchain,
``…/tenv/Terraform/1.17.2/terraform``, and the half worth reading is the arguments.
"""

from __future__ import annotations

import subprocess
from collections.abc import Mapping
from pathlib import Path

from tfschema.errors import TfschemaError


def run(
    command: list[str],
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float,
    error: type[TfschemaError],
) -> str:
    """Run one program to completion and return its standard output.

    ``timeout`` is required rather than defaulted, because the right ceiling is a
    property of the work: installing a Terraform and dumping a 112 megabyte schema
    are not the same wait, and a seam that guessed would eventually hang a run.

    Raises ``error`` both when the program could not be started and when it ran and
    refused, because the caller can do nothing different about the two.
    """
    try:
        completed = subprocess.run(  # noqa: S603 - a fixed argument list, never a shell
            command,
            cwd=cwd,
            env=None if env is None else dict(env),
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as problem:
        raise error(f"cannot run {' '.join(command)}: {problem}") from problem
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        where = "" if cwd is None else f" in {cwd}"
        raise error(f"{' '.join(command[1:])} failed{where}: {detail}")
    return completed.stdout
