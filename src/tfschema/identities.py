"""Comparing two resource identities.

An identity is how an ``import`` block names a resource that already exists, so a
change here changes what a practitioner has to write to adopt infrastructure rather
than what they write to create it. That is a different question from the one the
block walk answers, which is why it is asked here.

The shape is its own too: attributes directly, with no block to hold them, no nesting,
and two flags no ordinary attribute has. Terraform marshals those two from the same
``Required`` and ``Optional`` it marshals a block attribute's from, and renames them
on the way out, because what they govern is import rather than configuration.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from tfschema.jsonread import mapping
from tfschema.labels import type_label
from tfschema.rows import Location, Row, row
from tfschema.shapes import IDENTITY_FLAGS


def compare(
    old: Mapping[str, object], new: Mapping[str, object], location: Location
) -> Iterable[Row]:
    """Every change between two identity schemas, excluding the version above them."""
    old_attributes = mapping(old.get("attributes"))
    new_attributes = mapping(new.get("attributes"))
    for name in sorted(set(old_attributes) | set(new_attributes)):
        path = location.at(name)
        if name not in new_attributes:
            yield row(location, path, "attribute_removed", before=_type(old_attributes[name]))
        elif name not in old_attributes:
            yield row(location, path, "attribute_added", after=_type(new_attributes[name]))
        else:
            yield from _attribute(
                mapping(old_attributes[name]), mapping(new_attributes[name]), path, location
            )


def _attribute(
    old: Mapping[str, object], new: Mapping[str, object], path: str, location: Location
) -> Iterable[Row]:
    """One field of an identity: its type, and whether an import must supply it.

    The rows keep Terraform's rename rather than reusing ``required_set``: "mandatory
    to configure" and "mandatory to import" are different obligations, and a policy
    question asks about one of them.
    """
    for flag in IDENTITY_FLAGS:
        was, now = bool(old.get(flag)), bool(new.get(flag))
        if was != now:
            yield row(location, path, f"{flag}_set" if now else f"{flag}_cleared")

    before, after = _type(old), _type(new)
    if before != after:
        yield row(location, path, "type_changed", before=before, after=after)


def _type(schema: object) -> str:
    """An identity field's type. It is always a plain one: identities do not nest."""
    return type_label(mapping(schema).get("type"))
