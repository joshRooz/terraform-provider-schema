"""The commit grammar, enforced from the same module that documents it.

Every commit in this repository is written by a person, so the grammar is plain
[Conventional Commits](https://www.conventionalcommits.org) with a closed set of
types and scopes. Closing the scope set is the only opinion here: a vocabulary can be
read as a changelog, whereas free text becomes a second description of the subject.

This runs three ways and all of them reach these rules — as a ``commit-msg`` hook, over
a range in the pull request gate, and by hand. A hook reports every problem with a
message rather than the first, because a maintainer should not have to fix one
problem to discover the next.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from tfschema.errors import TfschemaError

#: Conventional Commits types. The list matches the branch-name types this repository
#: uses, so a branch and the commits on it are described the same way.
TYPES = frozenset(
    {"feat", "fix", "docs", "refactor", "test", "chore", "build", "ci", "style", "perf"}
)

#: A closed set, so that scopes stay a vocabulary rather than becoming free text.
SCOPES = frozenset({"tooling", "workflows", "docs", "deps", "manifest", "image"})

#: The longest subject that survives ``git log --oneline`` in a terminal unwrapped.
MAX_SUBJECT = 72

_SUBJECT = re.compile(
    r"^(?P<type>[a-z]+)(?:\((?P<scope>[^()]+)\))?(?P<breaking>!)?: (?P<description>.+)$"
)


class CommitError(TfschemaError, ValueError):
    """A commit message does not parse as a conventional commit at all."""


@dataclass(frozen=True)
class Subject:
    """A parsed Conventional Commits subject line."""

    type: str
    scope: str | None
    breaking: bool
    description: str


def parse_subject(line: str) -> Subject:
    match = _SUBJECT.match(line)
    if match is None:
        raise CommitError(
            f"the subject {line!r} is not a conventional commit; it must read "
            "'type(scope): description'"
        )
    return Subject(
        type=match["type"],
        scope=match["scope"],
        breaking=bool(match["breaking"]),
        description=match["description"],
    )


def lint(message: str) -> list[str]:
    """Every way one commit message breaks the grammar, rather than just the first."""
    lines = message.rstrip().splitlines()
    if not lines or not lines[0].strip():
        return ["the commit message is empty"]

    try:
        subject = parse_subject(lines[0])
    except CommitError as error:
        return [str(error)]

    problems = _lint_shape(lines, subject)
    if subject.type not in TYPES:
        known = ", ".join(sorted(TYPES))
        problems.append(f"{subject.type!r} is not a known type; use one of: {known}")
    if subject.scope is not None and subject.scope not in SCOPES:
        known = ", ".join(sorted(SCOPES))
        problems.append(f"{subject.scope!r} is not a known scope; use one of: {known}, or none")
    return problems


def _lint_shape(lines: list[str], subject: Subject) -> list[str]:
    problems = []
    if len(lines[0]) > MAX_SUBJECT:
        problems.append(f"the subject is {len(lines[0])} characters; keep it within {MAX_SUBJECT}")
    if subject.description.endswith("."):
        problems.append("the subject should not end with a period")
    if subject.description[:1].isupper():
        problems.append("the description should not start with a capital letter")
    if len(lines) > 1 and lines[1].strip():
        problems.append("leave a blank line between the subject and the body")
    if subject.breaking and "BREAKING CHANGE:" not in "\n".join(lines[1:]):
        problems.append("a '!' subject needs a 'BREAKING CHANGE:' footer saying what breaks")
    return problems
