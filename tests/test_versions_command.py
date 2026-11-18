"""The ``versions`` command, driven through ``main`` with no network.

``versions`` reaches the registry, which has no seam at the command layer yet:
``registry_for`` returns a concrete ``HttpRegistry``. The factory is therefore
monkeypatched in the module that imported it, which is the narrowest seam there is
today — a later refactor is expected to introduce a real one. Everything below the
patch is the production code: the registry client, the response parser and the
eligibility rules all run for real, against documents in the registry's own shape.

``export`` is served by the same command module; its tests are in
``test_export_command.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from tfschema.cli import main
from tfschema.commands import export
from tfschema.eligibility import RegistryError
from tfschema.registry import HttpRegistry

from .conftest import REPOSITORY_ROOT, repository_manifest

MANIFEST = str(REPOSITORY_ROOT / "providers.json")

#: The registry the manifest declares, which `versions` names in its header: the
#: provider source alone cannot tell a private-registry run from a public one.
HOST = repository_manifest().defaults.registry_host

#: The platform eligibility is filtered against, which is this host unless the
#: manifest overrides it. Read rather than written down, because the expected output
#: names it and this suite has to pass on whatever machine runs it.
PLATFORM = repository_manifest().defaults.platform

#: A platform this host is not, so "no build for this platform" is the reason given
#: whichever machine runs the suite.
OTHER_PLATFORM = "darwin_arm64" if PLATFORM != "darwin_arm64" else "linux_amd64"


def inject_registry(monkeypatch: pytest.MonkeyPatch, answer: Callable[[str], object]) -> list[str]:
    """Replace the registry factory with one whose transport is injected.

    ``registry_for`` returns a concrete client, so the factory is what gets patched;
    the client itself is the real one, which keeps discovery, retries and parsing in
    the test. Every error raised by ``answer`` here is non-retryable, so no test
    waits on the backoff policy that ``test_registry`` already covers.
    """
    requested: list[str] = []

    def fetch(url: str) -> object:
        requested.append(url)
        return answer(url)

    monkeypatch.setattr(export, "registry_for", lambda host: HttpRegistry(host, fetch=fetch))
    return requested


def versions_response(*entries: tuple[str, list[str], list[str]]) -> dict[str, object]:
    """A versions response in the shape the registry returns one."""
    return {
        "id": "hashicorp/tls",
        "versions": [
            {
                "version": version,
                "protocols": protocols,
                "platforms": [_platform(name) for name in platforms],
            }
            for version, protocols, platforms in entries
        ],
    }


def _platform(name: str) -> dict[str, str]:
    operating_system, _, architecture = name.partition("_")
    return {"os": operating_system, "arch": architecture}


#: Four published versions: two readable here, one speaking a protocol Terraform
#: cannot launch, and one with no build for this platform.
PUBLISHED = versions_response(
    ("0.1.0", ["4.0"], [PLATFORM]),
    ("3.0.0", ["5.0"], [PLATFORM]),
    ("4.0.0", ["5.0", "6.0"], [PLATFORM]),
    ("4.1.0", ["6.0"], [OTHER_PLATFORM]),
)


def test_versions_paints_what_can_be_read_apart_from_what_cannot(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Glyph and color carry the same fact, so neither is load bearing alone."""
    inject_registry(monkeypatch, lambda _url: PUBLISHED)

    status = main(["versions", "tls", "--manifest", MANIFEST, "--all", "--color", "always"])
    lines = capsys.readouterr().out.splitlines()

    assert status == 0
    assert lines[0].startswith("\033[1m"), lines[0]
    readable = [line for line in lines[1:] if "+ " in line]
    unreadable = [line for line in lines[1:] if "- " in line]
    assert all(line == f"  \033[32m+ {line[9:-4]}\033[0m" for line in readable), readable
    assert all(line.startswith("  \033[33m- ") for line in unreadable), unreadable


def test_versions_is_plain_when_the_listing_is_redirected(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    inject_registry(monkeypatch, lambda _url: PUBLISHED)

    assert main(["versions", "tls", "--manifest", MANIFEST, "--all"]) == 0
    assert "\033[" not in capsys.readouterr().out


def test_versions_lists_what_can_be_read_here(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    requested = inject_registry(monkeypatch, lambda _url: PUBLISHED)

    status = main(["versions", "tls", "--manifest", MANIFEST])

    assert status == 0
    assert capsys.readouterr().out == (
        f"hashicorp/tls at {HOST}: 2 of 4 readable on {PLATFORM}\n  3.0.0\n  4.0.0\n"
    )
    assert requested == ["https://registry.terraform.io/v1/providers/hashicorp/tls/versions"]


def test_versions_all_gives_a_reason_for_each_one_it_left_out(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """One ascending listing, with a glyph separating what can be read from what cannot.

    Not the readable ones and then the unreadable ones: two ascending groups are not
    in version order, and a reader following a provider's history reads it in order.
    """
    inject_registry(monkeypatch, lambda _url: PUBLISHED)

    status = main(["versions", "tls", "--manifest", MANIFEST, "--all"])

    assert status == 0
    assert capsys.readouterr().out == (
        f"hashicorp/tls at {HOST}: 2 of 4 readable on {PLATFORM}\n"
        "  - 0.1.0: speaks plugin protocol 4, and Terraform speaks 5, 6\n"
        "  + 3.0.0\n"
        "  + 4.0.0\n"
        f"  - 4.1.0: no {PLATFORM} build (built for {OTHER_PLATFORM})\n"
    )


@pytest.mark.parametrize(
    ("protocols", "platforms", "reason"),
    [
        (["4.0"], [PLATFORM], "speaks plugin protocol 4, and Terraform speaks 5, 6"),
        (["4.0", "7.0"], [PLATFORM], "speaks plugin protocol 4, 7, and Terraform speaks 5, 6"),
        (["6.0"], [OTHER_PLATFORM], f"no {PLATFORM} build (built for {OTHER_PLATFORM})"),
        (["6.0"], [], f"no {PLATFORM} build (built for no platforms)"),
        ([], [OTHER_PLATFORM], f"no {PLATFORM} build (built for {OTHER_PLATFORM})"),
        (
            ["4.0"],
            [OTHER_PLATFORM, "windows_386"],
            f"no {PLATFORM} build (built for {', '.join(sorted((OTHER_PLATFORM, 'windows_386')))})",
        ),
    ],
    ids=[
        "one protocol Terraform cannot launch",
        "several protocols, none of them Terraform's",
        "built, but not for this platform",
        "published with no builds at all",
        "no protocols advertised and no build here",
        "the platform is reported before the protocol",
    ],
)
def test_the_reason_a_version_cannot_be_read_here(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    protocols: list[str],
    platforms: list[str],
    reason: str,
) -> None:
    """``versions --all`` is the only thing that shows these, so this is where they are pinned."""
    inject_registry(monkeypatch, lambda _url: versions_response(("1.0.0", protocols, platforms)))

    status = main(["versions", "tls", "--manifest", MANIFEST, "--all"])

    assert status == 0
    assert capsys.readouterr().out == (
        f"hashicorp/tls at {HOST}: 0 of 1 readable on {PLATFORM}\n  - 1.0.0: {reason}\n"
    )


def test_a_version_advertising_no_protocols_is_readable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Only an advertised protocol set is checked; silence is not a refusal."""
    inject_registry(monkeypatch, lambda _url: versions_response(("1.0.0", [], [PLATFORM])))

    status = main(["versions", "tls", "--manifest", MANIFEST, "--all"])

    assert status == 0
    assert capsys.readouterr().out == (
        f"hashicorp/tls at {HOST}: 1 of 1 readable on {PLATFORM}\n  + 1.0.0\n"
    )


def test_versions_needs_no_manifest_when_the_provider_is_named_in_full(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    requested = inject_registry(monkeypatch, lambda _url: PUBLISHED)

    status = main(["versions", "hashicorp/tls"])

    assert status == 0
    assert capsys.readouterr().out.startswith(
        f"hashicorp/tls at {HOST}: 2 of 4 readable on {PLATFORM}\n"
    )
    assert requested == ["https://registry.terraform.io/v1/providers/hashicorp/tls/versions"]


def test_a_private_registry_is_discovered_before_it_is_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A host named on the command line is asked where it serves the protocol.

    And is named in the header: the provider source alone would have this run and a
    run against the public registry print the same first line.
    """
    monkeypatch.chdir(tmp_path)

    def answer(url: str) -> object:
        if url.endswith("/.well-known/terraform.json"):
            return {"providers.v1": "/api/v2/providers/"}
        return PUBLISHED

    requested = inject_registry(monkeypatch, answer)

    status = main(["versions", "registry.example.com/acme/thing"])

    assert status == 0
    assert capsys.readouterr().out.startswith(
        f"acme/thing at registry.example.com: 2 of 4 readable on {PLATFORM}\n"
    )
    assert requested == [
        "https://registry.example.com/.well-known/terraform.json",
        "https://registry.example.com/api/v2/providers/acme/thing/versions",
    ]


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (["google"], "no provider named 'google' in the manifest"),
        (["one/two/three/four"], "is not a provider address"),
        (["hashicorp/"], "is not a provider address"),
        (["registry_example.com/acme/thing"], "is not a hostname"),
    ],
    ids=[
        "an undeclared short name",
        "too many path segments",
        "a name that is empty",
        "a host that is not one",
    ],
)
def test_versions_reports_a_provider_it_cannot_resolve(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str],
    expected: str,
) -> None:
    def never(url: str) -> object:
        raise AssertionError(f"nothing should be fetched from {url}")

    inject_registry(monkeypatch, never)

    status = main(["versions", *arguments, "--manifest", MANIFEST])

    assert status == 1
    assert expected in capsys.readouterr().err


def test_a_registry_that_will_not_answer_is_reported_not_traced(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(url: str) -> object:
        raise RegistryError(f"{url} returned HTTP 404 Not Found")

    inject_registry(monkeypatch, refuse)

    status = main(["versions", "tls", "--manifest", MANIFEST])

    assert status == 1
    assert capsys.readouterr().err == (
        "error: https://registry.terraform.io/v1/providers/hashicorp/tls/versions "
        "returned HTTP 404 Not Found\n"
    )


def test_a_malformed_versions_response_names_the_location(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    inject_registry(monkeypatch, lambda _url: {"versions": [{"version": "not-a-version"}]})

    status = main(["versions", "tls", "--manifest", MANIFEST])

    assert status == 1
    assert "hashicorp/tls/versions.versions[0].version" in capsys.readouterr().err
