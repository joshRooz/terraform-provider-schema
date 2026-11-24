"""How a type is written in a row.

A row carries one value per side and has to fit on a line, so a type is reported as
its shape rather than its whole expression: ``list(object)``, not the object's fields
expanded. The full expression is always one ``--format patch`` away, and one measured
row carried 8 kilobytes of it before this.

The two mechanisms Terraform has for nesting are labelled the same way on purpose. A
provider served over plugin protocol 5 declares a structure as an object-typed
attribute; one served over protocol 6 can declare it as a structural object inside an
attribute instead. In a configuration both are written ``thing = { ... }``, and
Terraform computes the same type for both, so a reader of a row should not have to
know which protocol the provider served.

Kept apart from the walk in :mod:`tfschema.changes` because three different walks -
blocks, identities and signatures - all write values in this vocabulary, and because
a label is a rendering decision rather than a comparison.
"""

from __future__ import annotations

from collections.abc import Mapping

from tfschema.jsonread import mapping

#: How Terraform's own ``Object.specType`` reads a nesting mode, which is what makes
#: ``list(object)`` the honest label for a list-nested attribute rather than an
#: analogy: it is the type Terraform gives the attribute. ``group`` is absent
#: deliberately - the protocol has no such mode for an object, only for a block, so a
#: provider cannot send one.
_NESTED_LABELS = {
    "single": "object",
    "list": "list(object)",
    "set": "set(object)",
    "map": "map(object)",
}


def type_label(expression: object) -> str:
    """A type as its constructor chain, stopping at object fields.

    ``list(object)`` rather than the whole nested expression. The full type stays
    reconstructable from the schema files; what belongs in a row is the shape.
    """
    if isinstance(expression, str):
        return expression
    if isinstance(expression, list) and expression:
        head = expression[0]
        if head == "object":
            return "object"
        if head in ("list", "set", "map") and len(expression) > 1:
            return f"{head}({type_label(expression[1])})"
        return str(head)
    return "" if expression is None else str(expression)


def object_fields(expression: object) -> Mapping[str, object] | None:
    """The fields of an object type, reached through any collection wrappers."""
    current = expression
    while isinstance(current, list) and len(current) > 1 and current[0] in ("list", "set", "map"):
        current = current[1]
    if isinstance(current, list) and len(current) > 1 and current[0] == "object":
        fields = current[1]
        if isinstance(fields, dict):
            return fields
    return None


def nested_label(schema: object) -> str | None:
    """The type of an attribute that nests a structural object, else ``None``.

    ``None`` rather than an empty string, because an attribute that nests nothing and
    one whose container is malformed are different: the first has a type expression to
    read instead, and the second has a shape nobody should invent.
    """
    nested = mapping(schema).get("nested_type")
    if not isinstance(nested, dict):
        return None
    nesting = str(nested.get("nesting_mode") or "")
    # An unrecognized mode keeps its own name rather than being guessed at, exactly
    # as a block's does: Terraform can emit "invalid" for a zero value.
    return _NESTED_LABELS.get(nesting, nesting)


def attribute_type(schema: object) -> str:
    """The declared type of one attribute, for an add, a remove or a change to carry.

    An added argument carries the type a module author now has to write, and a removed
    one the type they had. Without it, answering "added as what?" means reading a
    patch: a second command, at a different level of detail.

    An attribute carries a type expression or a structural object, never both -
    Terraform's own schema validation refuses a schema that sets both - so this
    answers for either.
    """
    nested = nested_label(schema)
    return type_label(mapping(schema).get("type")) if nested is None else nested
