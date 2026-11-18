"""One module per command group, each owning both its arguments and its handler.

Keeping an argument definition next to the function that reads it is what stops the
two drifting apart, and it keeps every file small enough to hold in your head. The
root parser in :mod:`tfschema.cli` does nothing but call each ``register``.
"""

from __future__ import annotations

from collections.abc import Callable

from tfschema.commands import diff, export, lint, manifest, plumbing
from tfschema.commands.arguments import Subcommands

#: Called in order, so this is the order subcommands appear in ``--help``, and
#: ``diff`` leads because it is the command the tool exists for; the manifest chores
#: come after the two that read a schema. Each registrar is handed the group to
#: register in and the palette its help text is written with, because a parser is
#: where that decision is spent and these build the parsers.
REGISTRARS: tuple[Callable[[Subcommands], None], ...] = (
    diff.register,
    export.register,
    manifest.register,
    plumbing.register,
    lint.register,
)
