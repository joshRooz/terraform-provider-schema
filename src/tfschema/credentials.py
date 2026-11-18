"""Where a token for a registry host comes from.

Only a private registry needs one, and when it does, the token is already on the
machine: whoever runs this tool runs Terraform too, so asking them to configure a
second credential store would be a worse answer than reading the one they have.

Terraform's two mechanisms, in Terraform's own precedence:

* ``TF_TOKEN_<host>``, with the host's dots written as underscores. Highest, so a
  continuous integration job overrides whatever is on disk.
* the file ``terraform login`` writes, ``~/.terraform.d/credentials.tfrc.json``,
  which is JSON and so needs nothing to read it.

The ``credentials`` block in a hand-written ``.terraformrc`` is deliberately not
read. It is HCL, and the standard library cannot parse HCL: the choice would be a
dependency or a regular expression over somebody's configuration file, and neither is
worth it when exporting one environment variable covers the same ground.

Nothing here reaches the network, and no token is ever logged or put in an error
message. The subprocess Terraform runs in inherits this process's environment, so a
``TF_TOKEN_`` variable reaches ``terraform init`` without this module's help; what it
exists for is the registry queries tfschema makes itself.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from tfschema.errors import TfschemaError
from tfschema.jsonread import read_json_file

#: The prefix Terraform gives a host-specific token variable.
VARIABLE_PREFIX = "TF_TOKEN_"

#: Where ``terraform login`` stores what it was given, relative to the home directory.
CREDENTIALS_FILE = Path(".terraform.d") / "credentials.tfrc.json"


class CredentialsError(TfschemaError):
    """A credentials file is there but cannot be read."""


def token(
    host: str,
    *,
    environment: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> str | None:
    """The token configured for ``host``, or ``None`` if there is none.

    No token is not an error: the public registry needs none, and a private one that
    does will say so with an HTTP 401 that names the variable to set.
    """
    variables = environment if environment is not None else os.environ
    for name in variable_names(host):
        value = variables.get(name)
        if value and value.strip():
            return value.strip()
    return _from_login_file(host, home if home is not None else Path.home())


def variable_names(host: str) -> tuple[str, ...]:
    """The environment variables Terraform would accept for this host, best first.

    Dots become underscores. A dash may be written as a double underscore, because a
    dash is not a portable character in an environment variable name, but a literal
    dash is accepted too where the shell allows it — Terraform decodes both, so both
    are looked for here.
    """
    name = _ascii(host.strip().lower().rstrip("."))
    dotted = name.replace(".", "_")
    candidates = [VARIABLE_PREFIX + dotted.replace("-", "__")]
    if "-" in dotted:
        candidates.append(VARIABLE_PREFIX + dotted)
    return tuple(candidates)


def _ascii(host: str) -> str:
    """A host as Terraform spells it in a variable name: punycode, if it is not ASCII."""
    if host.isascii():
        return host
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        # Not a hostname this can encode. Leave it alone and let the lookup miss,
        # rather than inventing a spelling nothing would match.
        return host


def _from_login_file(host: str, home: Path) -> str | None:
    path = home / CREDENTIALS_FILE
    if not path.exists():
        return None

    document = read_json_file(path, error=CredentialsError)
    hosts = document.get("credentials") if isinstance(document, dict) else None
    if not isinstance(hosts, dict):
        raise CredentialsError(f"{path} has no credentials object")

    entry = hosts.get(host) or hosts.get(host.lower())
    if entry is None:
        return None
    if not isinstance(entry, dict) or not isinstance(entry.get("token"), str):
        raise CredentialsError(f"{path}: the entry for {host} has no token string")
    found: str = entry["token"]
    return found or None
