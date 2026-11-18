"""The one exception every part of this package raises.

The command line is the only layer that decides an exit status, so it needs a single
type to catch. Keeping that type here, rather than letting each module invent its
own, means adding a module never widens an `except` clause somewhere else.

The subclasses also inherit from a builtin that describes the failure honestly, so
callers outside this package can still catch `ValueError` for malformed content and
`RuntimeError` for a service that would not answer.
"""

from __future__ import annotations


class TfschemaError(Exception):
    """Anything this package refuses to do, with a message that says why."""
