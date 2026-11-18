"""The composition root: where a seam meets the implementation it runs with.

Every outside dependency in this package goes through a named seam, and each of those
seams takes its collaborators as arguments rather than reaching for them. Something
has to choose the real ones, once, as late as possible — and that is here, in the
layer that already knows a command line was typed.

It is a short module on purpose. Both functions are the point at which a test stops
being able to substitute anything, which is worth being able to see in one place.
"""

from __future__ import annotations

from pathlib import Path

from tfschema import credentials, tenv
from tfschema.materialize import Materializer
from tfschema.registry import HttpRegistry
from tfschema.terraform import plugin_cache


def materializer(root: Path) -> Materializer:
    """A materializer that finds each lens through tenv, installing it when absent."""
    cache = plugin_cache(root)
    return Materializer(
        work_root=root,
        resolve=lambda lens: tenv.terraform_for(lens, root, plugin_cache=cache),
    )


def registry_for(host: str) -> HttpRegistry:
    """The registry client for one host, carrying a token if one is configured.

    A private registry needs authenticating and the public one does not, and the
    difference is not something a caller should have to know: the token is looked up
    per host, from the same two places Terraform looks.
    """
    return HttpRegistry(host, token=credentials.token(host))
