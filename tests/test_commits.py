"""The commit grammar: one subject line, a closed vocabulary, and every problem at once."""

from __future__ import annotations

import pytest

from tfschema.commits import MAX_SUBJECT, CommitError, lint, parse_subject


@pytest.mark.parametrize(
    "message",
    [
        "feat: add the diff command",
        "feat(tooling): read lenses from the manifest",
        "fix(image): install tenv before the package",
        "docs: describe the two axes",
        "chore(deps): bump the pinned ruff",
        "refactor!: rename the row vocabulary\n\nBREAKING CHANGE: the column order moved",
        "feat: add the export command\n\nA body explaining why, which is the point of one.",
    ],
)
def test_conforming_messages_pass(message: str) -> None:
    assert lint(message) == []


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("", "empty"),
        ("add the diff command", "not a conventional commit"),
        ("feat add the diff command", "not a conventional commit"),
        ("Feat: add the diff command", "not a conventional commit"),
        ("wibble: add the diff command", "not a known type"),
        ("feat(engine): add the diff command", "not a known scope"),
        ("feat: add the diff command.", "should not end with a period"),
        ("feat: Add the diff command", "should not start with a capital letter"),
        ("feat: add the diff command\nthe body", "blank line between the subject and the body"),
        ("feat!: rename the row vocabulary", "BREAKING CHANGE"),
        (f"feat: {'x' * MAX_SUBJECT}", f"keep it within {MAX_SUBJECT}"),
    ],
)
def test_broken_messages_are_reported(message: str, expected: str) -> None:
    problems = lint(message)
    assert problems, f"expected a problem mentioning {expected!r}"
    assert any(expected in problem for problem in problems), problems


def test_every_problem_is_reported_at_once() -> None:
    """A hook should not make a maintainer fix one problem to discover the next."""
    problems = lint("wibble(engine): Add the thing.")

    assert len(problems) == 4
    assert any("period" in problem for problem in problems)
    assert any("capital letter" in problem for problem in problems)
    assert any("not a known type" in problem for problem in problems)
    assert any("not a known scope" in problem for problem in problems)


def test_a_scope_is_optional() -> None:
    assert lint("test: cover the lens axis") == []


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("feat: add it", ("feat", None, False, "add it")),
        ("feat(tooling): add it", ("feat", "tooling", False, "add it")),
        ("feat!: change it", ("feat", None, True, "change it")),
        ("feat(tooling)!: change it", ("feat", "tooling", True, "change it")),
    ],
)
def test_subject_parsing(line: str, expected: tuple[str, str | None, bool, str]) -> None:
    subject = parse_subject(line)
    assert (subject.type, subject.scope, subject.breaking, subject.description) == expected


def test_an_unparseable_subject_says_what_the_shape_should_be() -> None:
    with pytest.raises(CommitError, match=r"type\(scope\): description"):
        parse_subject("no colon here")
