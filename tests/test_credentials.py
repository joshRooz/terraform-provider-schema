"""Where a token comes from, and the shapes Terraform's own two sources take.

No network and no real home directory: a token is the one value in this tool that
must never be guessed at, logged, or read from somewhere the user did not put it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tfschema.credentials import (
    CREDENTIALS_FILE,
    CredentialsError,
    token,
    variable_names,
)


def write_login_file(home: Path, document: object) -> None:
    path = home / CREDENTIALS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("app.terraform.io", ("TF_TOKEN_app_terraform_io",)),
        ("registry.terraform.io", ("TF_TOKEN_registry_terraform_io",)),
        # A dash is not portable in a variable name, so Terraform accepts a double
        # underscore for it — and the literal, where a shell allows it.
        (
            "my-registry.example.com",
            ("TF_TOKEN_my__registry_example_com", "TF_TOKEN_my-registry_example_com"),
        ),
        ("REGISTRY.Example.COM", ("TF_TOKEN_registry_example_com",)),
        ("registry.example.com.", ("TF_TOKEN_registry_example_com",)),
    ],
)
def test_the_variable_name_follows_the_host(host: str, expected: tuple[str, ...]) -> None:
    assert variable_names(host) == expected


def test_a_non_ascii_host_is_punycoded_as_terraform_spells_it() -> None:
    """Terraform's own two examples, which differ in how they write the dash.

    ``例えば.com`` is documented as ``TF_TOKEN_xn--r8j3dr99h_com`` and ``café.fr`` as
    ``TF_TOKEN_xn____caf__dma_fr`` — the same rule, written both ways. Terraform
    decodes either, so both are offered, the portable spelling first.
    """
    assert variable_names("例えば.com") == (
        "TF_TOKEN_xn____r8j3dr99h_com",
        "TF_TOKEN_xn--r8j3dr99h_com",
    )
    assert variable_names("café.fr")[0] == "TF_TOKEN_xn____caf__dma_fr"


def test_the_environment_is_read_first(tmp_path: Path) -> None:
    """Which is what lets a continuous integration job override what is on disk."""
    write_login_file(tmp_path, {"credentials": {"registry.example.com": {"token": "from-disk"}}})

    found = token(
        "registry.example.com",
        environment={"TF_TOKEN_registry_example_com": "from-the-environment"},
        home=tmp_path,
    )

    assert found == "from-the-environment"


def test_the_login_file_is_read_when_the_environment_is_silent(tmp_path: Path) -> None:
    write_login_file(tmp_path, {"credentials": {"registry.example.com": {"token": "from-disk"}}})

    assert token("registry.example.com", environment={}, home=tmp_path) == "from-disk"


def test_no_token_anywhere_is_not_an_error(tmp_path: Path) -> None:
    """The public registry needs none, which is the overwhelmingly common case."""
    assert token("registry.terraform.io", environment={}, home=tmp_path) is None


def test_a_host_the_login_file_does_not_mention_is_not_an_error(tmp_path: Path) -> None:
    write_login_file(tmp_path, {"credentials": {"app.terraform.io": {"token": "elsewhere"}}})

    assert token("registry.example.com", environment={}, home=tmp_path) is None


def test_an_empty_variable_is_not_a_token(tmp_path: Path) -> None:
    found = token(
        "registry.example.com",
        environment={"TF_TOKEN_registry_example_com": "   "},
        home=tmp_path,
    )

    assert found is None


def test_surrounding_whitespace_is_trimmed(tmp_path: Path) -> None:
    """A token pasted into a variable often arrives with a newline attached."""
    found = token(
        "registry.example.com",
        environment={"TF_TOKEN_registry_example_com": "s3cret\n"},
        home=tmp_path,
    )

    assert found == "s3cret"


@pytest.mark.parametrize(
    ("document", "why"),
    [
        ("not json at all", "not valid JSON"),
        ({"nothing": {}}, "no credentials object"),
        ({"credentials": {"registry.example.com": {}}}, "has no token string"),
        ({"credentials": {"registry.example.com": {"token": 7}}}, "has no token string"),
    ],
)
def test_a_broken_login_file_is_reported_rather_than_ignored(
    tmp_path: Path, document: object, why: str
) -> None:
    """Terraform would fail on it too, and a silent 401 later is harder to diagnose."""
    path = tmp_path / CREDENTIALS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(document, str):
        path.write_text(document, encoding="utf-8")
    else:
        path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(CredentialsError, match=why):
        token("registry.example.com", environment={}, home=tmp_path)
