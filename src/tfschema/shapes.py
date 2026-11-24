"""What Terraform's schema document is made of, and what becomes of each field.

The document's shapes are Terraform's own, not the provider's: Terraform serializes
the plugin's reply through its own encoder, one struct per shape. Every field it emits
is therefore either compared by :mod:`tfschema.changes` or deliberately not, and
declaring both here is what makes the second case a decision instead of an oversight.
A field no shape declares is reported by :func:`unknown` rather than skipped in
silence, which is the one failure a comparison cannot detect after the fact: a
released provider carrying a schema fact this tool reads straight past.

That failure is not hypothetical. Terraform added a schema capability in six of the
minor releases between 1.6 and 1.17, and the ones that arrived as new *fields* rather
than new sections went unnoticed, because an unrecognized section was already refused
by :mod:`tfschema.split` and an unrecognized field was not refused by anything.

This module is the description of the input and imports nothing else from the
package, so the walk, the row vocabulary and the export layout can all read it
without reading each other. It is the one place a new Terraform release has to be
written down: add the field, state what becomes of it, and the walk and the
vocabulary follow.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

#: Why a descriptive field is not compared. Descriptions dominate the row count and
#: change nothing a module or a policy depends on, so they are read as text rather
#: than reported as changes.
PROSE = "descriptive text; read it with --format patch"

#: Stated for a field this tool can see and does not yet report, so that the gap is
#: visible in the declaration rather than only in the output it fails to produce.
NOT_YET = "not compared yet"

#: The boolean flags of an attribute inside a block, each yielding ``<flag>_set`` and
#: ``<flag>_cleared`` in the row vocabulary. These are the facts a module or a policy
#: actually depends on: whether an argument is mandatory, computed, sensitive.
ATTRIBUTE_FLAGS = ("required", "optional", "computed", "sensitive", "write_only", "deprecated")

#: The two flags of an identity attribute. Terraform marshals them from the same
#: ``Required`` and ``Optional`` it marshals a block attribute's from, and renames
#: them, because the operation they govern is ``terraform import`` rather than
#: configuration. The rename is worth keeping: "mandatory to configure" and
#: "mandatory to import" are different obligations, and a policy asks about one.
IDENTITY_FLAGS = ("required_for_import", "optional_for_import")


class Holding(StrEnum):
    """How a field holds the objects of another shape.

    A single object and a map of named objects are both JSON objects, so which one a
    field holds cannot be read off the document and has to be declared.
    """

    ONE = "one"
    MAP = "map"
    LIST = "list"


@dataclass(frozen=True)
class Shape:
    """One shape in the document: the fields it carries, and what becomes of each."""

    name: str
    #: Fields the comparison reads and reports changes in.
    compared: frozenset[str]
    #: Field to the reason it is not compared, so that every omission states itself.
    ignored: Mapping[str, str]
    #: Field to how it holds objects of another shape, by that shape's name. Named
    #: rather than referenced, because the shapes are mutually recursive: an
    #: attribute holds a nested type, which holds attributes.
    children: Mapping[str, tuple[Holding, str]] = field(default_factory=dict)

    @property
    def known(self) -> frozenset[str]:
        """Every field this shape is known to carry, whatever becomes of it."""
        return self.compared | frozenset(self.ignored)


#: ``{version, block}``: a managed resource, a data source, an ephemeral resource, a
#: list resource, a state store, or the provider's own configuration.
SCHEMA = Shape(
    name="schema",
    compared=frozenset({"block"}),
    ignored={"version": NOT_YET},
    children={"block": (Holding.ONE, "block")},
)

#: A block's own body. ``deprecated`` and ``deprecation_message`` are the same facts
#: an attribute carries, attached to a whole resource or to one of its blocks.
BLOCK = Shape(
    name="block",
    compared=frozenset({"attributes", "block_types"}),
    ignored={
        "description": PROSE,
        "description_kind": PROSE,
        "deprecated": NOT_YET,
        "deprecation_message": NOT_YET,
    },
    children={
        "attributes": (Holding.MAP, "attribute"),
        "block_types": (Holding.MAP, "block_type"),
    },
)

#: The wrapper around a nested block, which is where a block's nesting and its item
#: bounds live. The bounds are live here and dead on a nested attribute: the protocol
#: marks the object's copies deprecated and "never used".
BLOCK_TYPE = Shape(
    name="block_type",
    compared=frozenset({"nesting_mode", "block", "min_items", "max_items"}),
    ignored={},
    children={"block": (Holding.ONE, "block")},
)

#: One argument or attribute. ``type`` and ``nested_type`` are mutually exclusive:
#: Terraform's own schema validation refuses a schema that sets both, so an attribute
#: carries a type expression or a structural object, never the two.
ATTRIBUTE = Shape(
    name="attribute",
    compared=frozenset({"type", "deprecation_message", *ATTRIBUTE_FLAGS}),
    ignored={
        "description": PROSE,
        "description_kind": PROSE,
        "nested_type": NOT_YET,
    },
    children={"nested_type": (Holding.ONE, "nested_type")},
)

#: A structural object embedded in an attribute, which is how a provider served over
#: plugin protocol 6 expresses nesting. It can hold attributes and, unlike a block,
#: never further blocks.
NESTED_TYPE = Shape(
    name="nested_type",
    compared=frozenset(),
    ignored={"attributes": NOT_YET, "nesting_mode": NOT_YET},
    children={"attributes": (Holding.MAP, "attribute")},
)

#: The identity of a managed resource: what ``import`` blocks name it by.
IDENTITY_SCHEMA = Shape(
    name="identity_schema",
    compared=frozenset(),
    ignored={"version": NOT_YET, "attributes": NOT_YET},
    children={"attributes": (Holding.MAP, "identity_attribute")},
)

#: One field of an identity. A smaller shape than an attribute: no flags beyond the
#: two import ones, and never a nested type.
IDENTITY_ATTRIBUTE = Shape(
    name="identity_attribute",
    compared=frozenset(),
    ignored={"type": NOT_YET, "description": PROSE, **dict.fromkeys(IDENTITY_FLAGS, NOT_YET)},
)

#: An action, which carries a configuration block and nothing else.
ACTION_SCHEMA = Shape(
    name="action_schema",
    compared=frozenset({"block"}),
    ignored={},
    children={"block": (Holding.ONE, "block")},
)

#: A provider-defined function's signature.
FUNCTION = Shape(
    name="function",
    compared=frozenset(),
    ignored={
        "description": PROSE,
        "summary": PROSE,
        "return_type": NOT_YET,
        "parameters": NOT_YET,
        "variadic_parameter": NOT_YET,
        "deprecation_message": NOT_YET,
    },
    children={
        "parameters": (Holding.LIST, "parameter"),
        "variadic_parameter": (Holding.ONE, "parameter"),
    },
)

#: One parameter of a function. A caller supplies arguments by position, so a
#: parameter's name is documentation and its position is the contract.
PARAMETER = Shape(
    name="parameter",
    compared=frozenset(),
    ignored={
        "name": "a caller supplies arguments by position, so the name is documentation",
        "description": PROSE,
        "type": NOT_YET,
        "is_nullable": "no settled notation for it, and no measured provider sets it",
    },
)

#: Every shape, by the name its children are declared under.
SHAPES: Mapping[str, Shape] = {
    shape.name: shape
    for shape in (
        SCHEMA,
        BLOCK,
        BLOCK_TYPE,
        ATTRIBUTE,
        NESTED_TYPE,
        IDENTITY_SCHEMA,
        IDENTITY_ATTRIBUTE,
        ACTION_SCHEMA,
        FUNCTION,
        PARAMETER,
    )
}

#: Which shape each section of the document holds, which is also the list of sections
#: Terraform is known to emit. Measured by capturing one provider binary under every
#: Terraform minor from 1.6 to 1.17: ``functions`` arrives at 1.8,
#: ``ephemeral_resource_schemas`` at 1.10, ``resource_identity_schemas`` at 1.12,
#: ``list_resource_schemas`` and ``action_schemas`` at 1.14. A section is not merely
#: additive data: each appeared at a specific Terraform version, so an older lens is a
#: narrower view of the same provider.
#:
#: ``state_store_schemas`` is declared from Terraform's own serializer rather than
#: from a capture: no published provider emits one yet, because a state store needs
#: protocol 6 and the providers that serve it have not implemented one.
SECTION_SHAPES: Mapping[str, str] = {
    "provider": "schema",
    "resource_schemas": "schema",
    "data_source_schemas": "schema",
    "ephemeral_resource_schemas": "schema",
    "list_resource_schemas": "schema",
    "state_store_schemas": "schema",
    "resource_identity_schemas": "identity_schema",
    "action_schemas": "action_schema",
    "functions": "function",
}

#: The one section that holds a single schema rather than a map of named ones, so it
#: becomes ``provider.json`` beside the section directories of an export.
SINGULAR_SECTIONS = frozenset({"provider"})


def unknown(document: object) -> tuple[str, ...]:
    """Every field in this document that no shape declares, as ``shape.field``.

    Asked of a document rather than collected during a comparison, because it is a
    question about the input and not about a difference: one small walk, which the
    comparison neither carries nor has to know about. A new section is reported the
    same way, as ``provider_schemas.<section>``.

    Reported rather than refused. A Terraform release that adds a field should not
    stop the tool answering; it should stop the answer claiming to be complete. An
    export refuses instead, in :mod:`tfschema.split`, because a tree written without
    a section is wrong on disk afterward rather than merely incomplete on screen.
    """
    found: set[str] = set()
    for provider in _objects(_objects(document).get("provider_schemas")).values():
        for section, value in _objects(provider).items():
            name = SECTION_SHAPES.get(section)
            if name is None:
                found.add(f"provider_schemas.{section}")
                continue
            shape = SHAPES[name]
            if section in SINGULAR_SECTIONS:
                _visit(value, shape, found)
                continue
            for held in _objects(value).values():
                _visit(held, shape, found)
    return tuple(sorted(found))


def _visit(value: object, shape: Shape, found: set[str]) -> None:
    """Check one object against its shape, then descend into the shapes it holds."""
    fields = _objects(value)
    found.update(f"{shape.name}.{name}" for name in fields if name not in shape.known)

    for name, (holding, child) in shape.children.items():
        held = fields.get(name)
        if held is None:
            continue
        inner = SHAPES[child]
        if holding is Holding.ONE:
            _visit(held, inner, found)
        elif holding is Holding.MAP:
            for entry in _objects(held).values():
                _visit(entry, inner, found)
        elif isinstance(held, list):
            for entry in held:
                _visit(entry, inner, found)


def _objects(value: object) -> Mapping[str, object]:
    """Treat anything that is not an object as empty, which is what absent means here."""
    return value if isinstance(value, dict) else {}
