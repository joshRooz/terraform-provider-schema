"""The machine-readable document: one comparison run, as versioned JSON.

``--format tsv`` answers a question in one ``awk`` line and ``--format table`` answers
it on a screen. Neither is a contract a program should be built on: a tab-separated
line has no types, nothing to say which field is absent rather than empty, and no
room for the context without repeating it on every row. This is that contract.

Each side of a comparison is an object: ``from`` and ``to``, each carrying a
``provider_version`` and a ``terraform_version``. The pairing is the structure of the
thing being described — a comparison has two sides and each side has both versions —
and flattening it to ``from_provider_version`` and three siblings made the reader
reassemble that by reading the key names. It also reads badly anywhere JSON is turned
into something else: ``yq -P`` prints four unrelated lines where the shape of the
question should be visible at a glance.

Both sides always carry both versions, whichever axis moved: on the provider axis the
two Terraform versions are equal, and across lenses the two provider versions are. A
document whose *shape* depended on the question asked would be the worst outcome for
anything written against it, so a consumer never branches — it reads
``.from.provider_version`` and gets an answer either way.

The row keys are :mod:`tfschema.rows`'s own, so one vocabulary covers all three
formats. The provider is named by its fully qualified address, which is what
Terraform itself uses as a provider's identity, rather than by the short name a
reader types. ``before`` and ``after`` are ``null`` rather than ``""`` when a change does
not carry a value, because "no value" and "the empty string" are different facts and
JSON can tell them apart where a tab-separated line cannot.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence

from tfschema.diff import Comparison
from tfschema.materialize import Material
from tfschema.release import tool_version
from tfschema.rows import Row, clean, order

#: The contract's version. It goes up when a consumer would have to change: a key
#: renamed or removed, or a value's meaning changed. A key added does not raise it.
SCHEMA_VERSION = 2


def payload(comparisons: Iterable[Comparison]) -> dict[str, object]:
    """One run as a plain mapping, ready for :func:`json.dumps`."""
    return {
        "schema_version": SCHEMA_VERSION,
        "tool_version": tool_version(),
        "comparisons": [_comparison(comparison) for comparison in comparisons],
    }


def render(comparisons: Iterable[Comparison]) -> str:
    """The document as JSON, with a trailing newline so a shell can append to it."""
    return json.dumps(payload(comparisons), indent=2, ensure_ascii=False) + "\n"


def _comparison(comparison: Comparison) -> dict[str, object]:
    left, right = comparison.left, comparison.right
    rows: Sequence[Row] = order(comparison.rows)
    return {
        "provider": left.cell.provider_address,
        "from": _side(left),
        "to": _side(right),
        "counts": {"changes": len(rows), "objects": len(comparison.objects())},
        "changes": [_change(row) for row in rows],
    }


def _side(material: Material) -> Mapping[str, object]:
    """One side of the comparison: both versions that decided what it could see."""
    return {
        "provider_version": str(material.version),
        "terraform_version": str(material.terraform_version),
    }


def _change(row: Row) -> Mapping[str, object]:
    return {
        "kind": row.kind,
        "name": row.name,
        "path": row.path,
        "target": row.target,
        "change": row.change,
        "before": _value(row.before),
        "after": _value(row.after),
    }


def _value(value: str) -> str | None:
    """A value a change does not carry is absent, not empty."""
    return clean(value) if value else None
