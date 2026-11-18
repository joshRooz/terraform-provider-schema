"""This machine, in Terraform's own spelling.

One fact, in the one spelling that matters: the platform string Terraform reports and
the registry uses, which is what makes a provider's advertised builds comparable with
the machine asking for them. The manifest is its caller — a declared platform is
optional, and this is what an undeclared one defaults to.

It lives here rather than beside the code that runs Terraform because asking which
platform this is must not cost an import of ``subprocess``, ``tempfile`` and
``shutil``: reading a manifest is pure validation, and the answer needs nothing but
:mod:`platform`.
"""

from __future__ import annotations

import platform


def host_platform() -> str:
    """This machine, in Terraform's own spelling of a platform: ``linux_amd64``.

    The same spelling the registry uses to report which builds a provider version
    has, which is why eligibility can be filtered against it before any download.
    """
    machine = platform.machine().lower()
    architecture = {"x86_64": "amd64", "aarch64": "arm64"}
    return f"{platform.system().lower()}_{architecture.get(machine, machine)}"
