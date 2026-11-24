"""Shared fixtures: real schema documents, small enough to keep in the repository.

The documents are genuine ``terraform providers schema -json`` output for two
published ``random`` releases, so the tests exercise the shapes Terraform actually
emits rather than invented ones. The two versions differ by exactly one added object,
and that object's name already exists in another section, which is the case a
maintainer is most likely to get wrong.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tfschema import manifest as manifest_reader
from tfschema.changes import compare
from tfschema.manifest import DEFAULT_MANIFEST
from tfschema.materialize import Material
from tfschema.rows import Context
from tfschema.scope import Cell, Manifest
from tfschema.semver import Version

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
REGISTRY_FIXTURES = FIXTURES / "registry"

RANDOM_ADDRESS = "registry.terraform.io/hashicorp/random"
TLS_ADDRESS = "registry.terraform.io/hashicorp/tls"


#: The transition the comparison tests describe, which is the one the fixtures hold.
COMPARISON = Context(
    lens="1.17",
    provider="hashicorp/random",
    to_version=Version.parse("3.9.1"),
    from_version=Version.parse("3.8.0"),
)


def document(**sections: Any) -> dict[str, Any]:
    """A schema document holding the sections a test cares about and nothing else."""
    return {"format_version": "1.0", "provider_schemas": {RANDOM_ADDRESS: sections}}


def resource(**attributes: Any) -> dict[str, Any]:
    """One object of the commonest shape: a version and a block holding attributes."""
    return {"version": 0, "block": {"attributes": attributes}}


def block(nesting: str = "list", **inner: Any) -> dict[str, Any]:
    """One nested block, as a provider served over either protocol declares it."""
    return {"nesting_mode": nesting, "block": {"attributes": inner}}


def nested(mode: str = "single", **attributes: Any) -> dict[str, Any]:
    """One attribute nesting a structural object, which needs plugin protocol 6."""
    return {"nested_type": {"nesting_mode": mode, "attributes": attributes}}


def rows(before: object, after: object) -> list[tuple[str, str, str, str, str]]:
    """Each row reduced to what a reader cares about.

    Shared by every comparison test, because four of them now walk a different shape
    of object and all of them read the result the same way.
    """
    return [
        (row.section, row.name, row.path, row.change, f"{row.before}->{row.after}")
        for row in compare(before, after, COMPARISON)
    ]


def repository_manifest() -> Manifest:
    """The manifest this repository actually declares, which the tests treat as real."""
    return manifest_reader.load(REPOSITORY_ROOT / DEFAULT_MANIFEST)


def side(scope: str, version: str, fixture: str | None = None) -> Material:
    """One side of a comparison, built straight from a fixture.

    Shared because both the comparison tests and the machine-readable document tests
    need a real pair of schemas, and a second copy of this would be a second thing to
    keep true.
    """
    target: Cell = cell(scope)
    return Material(
        cell=target,
        version=Version.parse(version),
        document=load_fixture(fixture or f"random-{version}.json"),
        terraform_version=target.lens.version,
    )


def cell(scope: str) -> Cell:
    """One cell, by the ``provider/lens`` scope that names it in output."""
    manifest = repository_manifest()
    name, _, label = scope.partition("/")
    return Cell(
        provider=manifest.provider(name),
        lens=manifest.lens(label),
        registry_host=manifest.defaults.registry_host,
        platform=manifest.defaults.platform,
    )


def load_fixture(name: str) -> dict[str, object]:
    document: dict[str, object] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return document


def load_registry_fixture(name: str) -> dict[str, object]:
    """A real registry response, recorded from registry.terraform.io.

    The ``tls`` versions response is verbatim. The ``aws`` one is a slice holding the
    versions that matter here: the one malformed protocols record in the registry and
    its well-formed neighbor, the floor of each major series, and the newest release.
    """
    document: dict[str, object] = json.loads((REGISTRY_FIXTURES / name).read_text(encoding="utf-8"))
    return document


@pytest.fixture(autouse=True)
def _no_inherited_color(monkeypatch: pytest.MonkeyPatch) -> None:
    """Neither color variable may leak in from the machine running the tests.

    Every command now decides about color the way a real run does, so a sandbox
    that exports FORCE_COLOR — this project's own does, to 3 — would otherwise
    color the output these tests read, and the assertions would be about the
    machine rather than about the code. A test that wants color asks for it, with
    an explicit mode or an explicit palette.
    """
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)


@pytest.fixture
def random_3_9_1() -> dict[str, object]:
    return load_fixture("random-3.9.1.json")


@pytest.fixture
def executable_root() -> Iterator[Path]:
    """A scratch directory on a filesystem that can execute programs.

    pytest's ``tmp_path`` is under the system temporary directory, which is mounted
    ``noexec`` on hardened hosts and in this project's own development container.
    Materializing a side launches a provider plugin, which is a downloaded executable,
    so these tests need a root the real thing would accept. The repository volume is
    one by definition, and the directory used here is already ignored.
    """
    base = REPOSITORY_ROOT / ".tfschema-work" / "tests"
    base.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(dir=base))
    try:
        yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)
