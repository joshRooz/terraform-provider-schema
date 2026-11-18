"""Which version of this tool is running.

Separate from :mod:`tfschema.semver`, which parses the versions of other things —
providers and Terraform. This answers the question about tfschema itself, and it is
its own module because three callers want it and none of them should import the
command line to get it: the ``--version`` banner, the machine-readable document, and
anyone debugging a document somebody else produced.
"""

from __future__ import annotations

from importlib import metadata

from tfschema.errors import TfschemaError
from tfschema.process import run

#: Releases are tagged ``v1.2.3``. Matching the shape explicitly means a tag of any
#: other shape cannot be mistaken for this tool's version.
_RELEASE_TAG_GLOB = "v[0-9]*"

_DESCRIBE = ["git", "describe", "--tags", "--dirty", "--match", _RELEASE_TAG_GLOB]

#: Short, because this answer is wanted before anything else happens and a git that
#: is wedged must not be what delays a run.
_TIMEOUT = 5.0


def tool_version() -> str:
    """The installed package version, else the newest release tag, else ``dev``.

    Installed first, because that is how the container runs and the container has no
    git. ``--always`` is deliberately omitted: it would report a bare commit hash,
    which is not a version, in the common case of a clone with no release tag yet.

    No git failure is an error here. A missing git, a clone with no tags and a
    directory that is not a repository all mean the same thing — nobody can say which
    release this is — and reporting a version is never worth failing a run over. The
    seam is asked for the base type so that the message it would have raised is
    discarded along with the distinction.

    **The suffixes git describe adds are kept on purpose.** A tree with commits past
    a tag reports ``1.2.3-4-gdeadbee`` and a dirty one reports ``1.2.3-dirty``; both
    are valid SemVer, whose pre-release identifiers are dot-separated runs of ASCII
    alphanumerics and hyphens, and :func:`tfschema.semver.Version.parse` accepts
    either. They are also the informative answer: a schema document produced from an
    uncommitted working tree is not reproducible from any tag, and its
    ``tool_version`` is the only place that can say so. The one consequence to know
    is SemVer precedence — a pre-release sorts below its release, so
    ``1.2.3-4-gdeadbee`` orders *before* ``1.2.3`` despite being the later build.
    Nothing here orders these: the value is displayed and recorded, never compared.

    ``removeprefix`` stripping a single ``v`` is likewise sufficient rather than
    careless. ``--match v[0-9]*`` only ever considers a tag whose second character is
    a digit, so a ``vv1.2.3`` tag cannot be what git describes in the first place.
    """
    try:
        return metadata.version("tfschema")
    except metadata.PackageNotFoundError:
        pass
    try:
        described = run(_DESCRIBE, timeout=_TIMEOUT, error=TfschemaError).strip()
    except TfschemaError:
        return "dev"
    return described.removeprefix("v") if described else "dev"
