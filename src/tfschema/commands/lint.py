"""The ``lint-commits`` command: the written grammar, enforced.

One message at a time, from a file or from standard input. Walking a revision range
is deliberately left to ``scripts/lint-commits.sh``, which already drives git: this
package runs Terraform and compares JSON, and giving it a second reason to shell out
to git would mean the container had to carry git for a check that only ever runs on a
developer's machine or in the pull request gate.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from tfschema.commands.arguments import Subcommands, subcommand
from tfschema.commits import lint
from tfschema.errors import TfschemaError

#: What a caller passes to read the message from standard input instead of a file.
STDIN = "-"

#: Shown under ``tfschema lint-commits --help``.
_DESCRIPTION = (
    "Reads one message from a file, as a commit-msg hook does, or from standard "
    "input. Every problem is reported rather than the first, because a "
    "maintainer should not have to fix one to discover the next. There is no "
    "--range here deliberately: scripts/lint-commits.sh walks a revision range "
    "and feeds each message in, which keeps git out of this package and so out "
    "of the container image."
)


#: Also shown under ``tfschema lint-commits --help``. The hook invocation and the
#: standard input one, because the flag list says neither: the message file a
#: commit-msg hook is handed is the first, and the name that means standard input is
#: the second.
_EXAMPLES = """examples:
  # what a commit-msg hook runs, against the message git has just written
  tfschema lint-commits --message-file .git/COMMIT_EDITMSG

  # from standard input, which is what the file name '-' means
  tfschema lint-commits --message-file -

scripts/lint-commits.sh walks a revision range and feeds each message through this.
"""


def register(subcommands: Subcommands) -> None:
    command = subcommand(
        subcommands,
        "lint-commits",
        summary="check one commit message against the repository's grammar",
        description=_DESCRIPTION,
        epilog=_EXAMPLES,
    )
    command.add_argument(
        "--message-file",
        type=Path,
        required=True,
        metavar="FILE",
        help=f"a file holding one commit message, or {STDIN!r} for standard input",
    )
    # No --color: every line this writes is either a finding a reader fixes or the
    # subject line echoed back, which is text from the message and not this tool's.
    command.set_defaults(handler=_lint_commits)


def _lint_commits(arguments: argparse.Namespace) -> int:
    message = _read(arguments.message_file)
    problems = lint(_without_comments(message))
    if not problems:
        return 0

    subject = message.splitlines()[0] if message.strip() else "(empty)"
    print(subject)
    for problem in problems:
        print(f"  - {problem}")
    return 1


def _read(path: Path) -> str:
    if str(path) == STDIN:
        return sys.stdin.read()
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise TfschemaError(f"cannot read the commit message at {path}: {error}") from error


def _without_comments(message: str) -> str:
    """Drop the comment lines git appends to a message template."""
    return "\n".join(line for line in message.splitlines() if not line.startswith("#"))
