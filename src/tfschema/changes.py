"""Computing what changed between two generated schema documents.

This is the comparison itself, kept separate from the row format it is written
to. It is a pure function of two schema documents, which is what lets the whole
vocabulary be tested against real provider releases without a repository.

Two rules shape the walk. **Prose is excluded**: descriptions and
``description_kind`` dominate the row count and change nothing about a module or a
policy, so ``--format patch`` is where they are read. And **object-typed attributes are
decomposed, one path per field**, because legacy SDK blocks surface as computed
object-typed attributes; without decomposition a single ``type_changed`` row carries
an entire nested type expression and says nothing actionable.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from tfschema.rows import Context, Location, Row, RowError, Target, row
from tfschema.shapes import (
    ATTRIBUTE_FLAGS,
    FUNCTION,
    IDENTITY_FLAGS,
    IDENTITY_SCHEMA,
    SECTION_SHAPES,
    SINGULAR_SECTIONS,
)

#: The flags that belong to an attribute and nowhere else, so the generic loop can
#: stay generic. Deprecation is handled with its message, because the two are one
#: fact and Terraform attaches them in three places.
_ATTRIBUTE_ONLY_FLAGS = tuple(flag for flag in ATTRIBUTE_FLAGS if flag != "deprecated")


def compare(before: object, after: object, context: Context) -> tuple[Row, ...]:
    """Every change between two schema documents, in canonical order."""
    old = _provider_schema(before, context)
    new = _provider_schema(after, context)
    rows: list[Row] = []
    for section in sorted(set(old) | set(new)):
        rows.extend(_section(old.get(section), new.get(section), section, context))
    return tuple(sorted(set(rows), key=lambda row: row.sort_key))


def _provider_schema(document: object, context: Context) -> Mapping[str, object]:
    if not isinstance(document, dict):
        raise RowError(f"{context.provider}: a schema document must be an object")
    schemas = document.get("provider_schemas")
    if not isinstance(schemas, dict) or len(schemas) != 1:
        raise RowError(f"{context.provider}: expected exactly one provider in the document")
    only = next(iter(schemas.values()))
    if not isinstance(only, dict):
        raise RowError(f"{context.provider}: the provider schema must be an object")
    return only


def _section(old: object, new: object, section: str, context: Context) -> Iterable[Row]:
    """Compare one section, whether it holds a single schema or a map of named ones."""
    if section in SINGULAR_SECTIONS:
        if isinstance(old, dict) and isinstance(new, dict):
            yield from _object(old, new, Location(context, section, section))
        return

    old_objects = _mapping(old)
    new_objects = _mapping(new)
    for name in sorted(set(old_objects) | set(new_objects)):
        location = Location(context, section, name)
        if name not in new_objects:
            # One row for the object, not one per attribute inside it. The removal is
            # the finding; its contents are in history.
            yield row(location, "", "object_removed")
        elif name not in old_objects:
            yield row(location, "", "object_added")
        else:
            before, after = old_objects[name], new_objects[name]
            if isinstance(before, dict) and isinstance(after, dict):
                yield from _object(before, after, location)


def _object(
    old: Mapping[str, object], new: Mapping[str, object], location: Location
) -> Iterable[Row]:
    """Compare two objects according to the shape their section holds.

    Which shape that is comes from :mod:`tfschema.shapes` rather than from guessing
    at the document, because the section is what decides it: a resource and a state
    store are a version and a block, an identity is a version and bare attributes,
    and the two have no field in common to tell them apart by.
    """
    shape = SECTION_SHAPES.get(location.section)
    if shape == IDENTITY_SCHEMA.name:
        yield from _identity(old, new, location)
        return
    if shape == FUNCTION.name:
        yield from _function(old, new, location)
        return
    yield from _schema(old, new, location)


def _function(
    old: Mapping[str, object], new: Mapping[str, object], location: Location
) -> Iterable[Row]:
    """Compare one provider-defined function: its signature, and its deprecation.

    A signature is one row rather than one per parameter, because the contract a
    caller has with a function is the whole of it: how many arguments, of what types,
    in what order, and what comes back. A call site is positional, so a parameter's
    name is documentation and its position is the obligation - which also means that
    reordering two arguments of the same type is not expressible in the schema at all,
    any more than the set of values an argument accepts is.
    """
    yield from _deprecation(old, new, "", location, Target.OBJECT)

    before, after = signature(old), signature(new)
    if before != after:
        yield row(location, "", "signature_changed", before=before, after=after)


def signature(schema: object) -> str:
    """One function signature as a caller writes the call: ``(string, bool) -> string``.

    A variadic tail is marked ``...``, which is Terraform's own notation for it in a
    function's documentation rather than one invented here. Public for the same reason
    :func:`type_label` is: it is the vocabulary a row is read in.
    """
    function = _mapping(schema)
    parameters = function.get("parameters")
    parts = (
        [type_label(_mapping(parameter).get("type")) for parameter in parameters]
        if isinstance(parameters, list)
        else []
    )

    variadic = function.get("variadic_parameter")
    if isinstance(variadic, dict):
        parts.append(f"{type_label(variadic.get('type'))}...")

    return f"({', '.join(parts)}) -> {type_label(function.get('return_type'))}"


def _identity(
    old: Mapping[str, object], new: Mapping[str, object], location: Location
) -> Iterable[Row]:
    """Compare one resource identity: its version, and the fields an import names.

    This is the surface an ``import`` block addresses a resource by, so a change here
    changes what a practitioner has to write to adopt something that already exists.
    It holds attributes directly, with no block, which is why it is walked apart from
    a schema rather than through it.
    """
    yield from _schema_version(old, new, location)

    old_attributes = _mapping(old.get("attributes"))
    new_attributes = _mapping(new.get("attributes"))
    for name in sorted(set(old_attributes) | set(new_attributes)):
        path = location.at(name)
        if name not in new_attributes:
            yield row(
                location, path, "attribute_removed", before=_identity_type(old_attributes[name])
            )
        elif name not in old_attributes:
            yield row(location, path, "attribute_added", after=_identity_type(new_attributes[name]))
        else:
            yield from _identity_attribute(
                _mapping(old_attributes[name]), _mapping(new_attributes[name]), path, location
            )


def _identity_attribute(
    old: Mapping[str, object], new: Mapping[str, object], path: str, location: Location
) -> Iterable[Row]:
    """One field of an identity: its type, and whether an import must supply it.

    Terraform marshals the two flags from the same ``Required`` and ``Optional`` an
    ordinary attribute carries and renames them, because what they govern is import
    rather than configuration. The rows keep the rename: "mandatory to configure" and
    "mandatory to import" are different obligations, and a query asks about one.
    """
    for flag in IDENTITY_FLAGS:
        was, now = bool(old.get(flag)), bool(new.get(flag))
        if was != now:
            yield row(location, path, f"{flag}_set" if now else f"{flag}_cleared")

    before, after = _identity_type(old), _identity_type(new)
    if before != after:
        yield row(location, path, "type_changed", before=before, after=after)


def _identity_type(schema: object) -> str:
    """An identity field's type. It is always a plain one: identities do not nest."""
    return type_label(_mapping(schema).get("type"))


def _schema(
    old: Mapping[str, object], new: Mapping[str, object], location: Location
) -> Iterable[Row]:
    """Compare one object: its schema version, and the block where most findings live.

    The shape behind a resource, a data source, an ephemeral resource, a list
    resource, a state store, an action and the provider's own configuration. An action
    carries only a block and the provider only a version of zero, and both are read
    here rather than special-cased, because the fields they do not have cost nothing
    to look for.
    """
    yield from _schema_version(old, new, location)

    old_block, new_block = old.get("block"), new.get("block")
    if isinstance(old_block, dict) and isinstance(new_block, dict):
        # The empty path is the object itself, which is what it means for every other
        # change too: a whole resource deprecated reads beside object_added.
        yield from _deprecation(old_block, new_block, "", location, Target.OBJECT)
        yield from _block(old_block, new_block, location)


def _schema_version(
    old: Mapping[str, object], new: Mapping[str, object], location: Location
) -> Iterable[Row]:
    """A bump in the version Terraform upgrades stored state through.

    Not a change to the configuration surface, and still the fact with the longest
    reach: Terraform upgrades existing state to the new version on first read, and
    selecting the older provider afterward fails with "the current state of ... was
    created by a newer provider version". So a release that bumps it closes the door
    back, and 22 azurerm resources bumped nothing else in one measured transition,
    which left them out of the report altogether.

    Every section that carries an object version is read here, identity schemas
    included: Terraform versions a resource's identity separately from its schema.
    """
    before, after = old.get("version"), new.get("version")
    if before != after:
        yield row(
            location,
            "",
            "schema_version_changed",
            before=_number(before),
            after=_number(after),
        )


def _number(value: object) -> str:
    """A version as a row shows it, where absent and zero are not the same thing."""
    return "" if value is None else str(value)


def _block(
    old: Mapping[str, object], new: Mapping[str, object], location: Location
) -> Iterable[Row]:
    yield from _attributes(old, new, location)
    yield from _nested_blocks(old, new, location)


def _attributes(
    old: Mapping[str, object], new: Mapping[str, object], location: Location
) -> Iterable[Row]:
    old_attributes = _mapping(old.get("attributes"))
    new_attributes = _mapping(new.get("attributes"))
    for name in sorted(set(old_attributes) | set(new_attributes)):
        path = location.at(name)
        if name not in new_attributes:
            yield row(
                location, path, "attribute_removed", before=_attribute_type(old_attributes[name])
            )
        elif name not in old_attributes:
            yield row(
                location, path, "attribute_added", after=_attribute_type(new_attributes[name])
            )
        else:
            yield from _attribute(
                _mapping(old_attributes[name]), _mapping(new_attributes[name]), path, location
            )


def _attribute_type(schema: object) -> str:
    """The declared type of one attribute, for an add or a remove to carry.

    An added argument carries the type a module author now has to write, and a
    removed one the type they had. Without it, answering "added as what?" means
    reading a patch: a second command, at a different level of detail.

    An attribute carries a type expression or a structural object, never both, so
    this answers for either. The two are written the same way in a configuration -
    ``thing = { ... }`` - and a reader should not have to know which plugin protocol
    the provider served in order to read the row.
    """
    nested = nested_label(schema)
    return type_label(_mapping(schema).get("type")) if nested is None else nested


def nested_label(schema: object) -> str | None:
    """The type of an attribute that nests a structural object, else ``None``.

    Terraform computes it from the nesting mode: the object itself when a single one
    is nested, and a collection of that object otherwise. Reporting the same labels
    an object-typed attribute reports is not a convenience - it is the type
    Terraform gives the attribute, so a row names what the attribute is rather than
    how the provider happened to declare it.

    Public because a reader of this module needs the mapping to hand, and because
    ``type_label`` beside it is public for the same reason.
    """
    nested = _mapping(schema).get("nested_type")
    if not isinstance(nested, dict):
        return None
    nesting = str(nested.get("nesting_mode") or "")
    # An unrecognized mode keeps its own name rather than being guessed at, exactly
    # as a block's does: Terraform can emit "invalid" for a zero value.
    return _NESTED_LABELS.get(nesting, nesting)


#: How Terraform's own Object.specType reads a nesting mode, which is what makes
#: ``list(object)`` the honest label for a list-nested attribute rather than an
#: analogy. ``group`` is absent deliberately: the protocol has no such mode for an
#: object, only for a block, so a provider cannot send one.
_NESTED_LABELS = {
    "single": "object",
    "list": "list(object)",
    "set": "set(object)",
    "map": "map(object)",
}


def _deprecation(
    old: Mapping[str, object],
    new: Mapping[str, object],
    path: str,
    location: Location,
    target: Target,
) -> Iterable[Row]:
    """The deprecated flag and its message, wherever the two are attached.

    Terraform puts them on an object's own block, on a nested block and on an
    attribute, with the same two fields each time, so this is one comparison called
    from three places rather than three that could drift. The target is the caller's
    because only the caller knows which of the three it is looking at.
    """
    was, now = bool(old.get("deprecated")), bool(new.get("deprecated"))
    if was != now:
        yield row(location, path, "deprecated_set" if now else "deprecated_cleared", target=target)

    old_message, new_message = old.get("deprecation_message"), new.get("deprecation_message")
    if old_message != new_message:
        yield row(
            location,
            path,
            "deprecation_message_changed",
            before=str(old_message or ""),
            after=str(new_message or ""),
            target=target,
        )


def _attribute(
    old: Mapping[str, object], new: Mapping[str, object], path: str, location: Location
) -> Iterable[Row]:
    for flag in _ATTRIBUTE_ONLY_FLAGS:
        was, now = bool(old.get(flag)), bool(new.get(flag))
        if was != now:
            yield row(location, path, f"{flag}_set" if now else f"{flag}_cleared")

    yield from _deprecation(old, new, path, location, Target.ATTRIBUTE)

    before, after = _attribute_type(old), _attribute_type(new)
    if before != after:
        yield row(location, path, "type_changed", before=before, after=after)

    # The decomposition that makes a row actionable: an attribute whose type is
    # an object is walked field by field, exactly as a block is.
    old_type, new_type = old.get("type"), new.get("type")
    old_fields, new_fields = object_fields(old_type), object_fields(new_type)
    if old_fields is not None and new_fields is not None:
        yield from _object_fields(old_fields, new_fields, location.inside(path))

    yield from _nested_attributes(old, new, path, location)


def _nested_attributes(
    old: Mapping[str, object], new: Mapping[str, object], path: str, location: Location
) -> Iterable[Row]:
    """Walk inside an attribute that nests a structural object.

    The interior is attributes and only attributes - the protocol gives an object no
    way to hold a block - and they are the same shape as any other attribute, which
    is why this hands them to the same comparison rather than to a second one. It is
    the attribute's answer to what :func:`_nested_block` does for a block.

    Where it matters: a provider served over plugin protocol 6 may declare its whole
    structure this way, so for awscc 59% of the attribute surface and for cloudflare
    63% hangs off here, nested as deep as ten levels. For a provider served over
    protocol 5 there is nothing to walk, because the protocol cannot express it.
    """
    old_nested, new_nested = old.get("nested_type"), new.get("nested_type")
    if isinstance(old_nested, dict) and isinstance(new_nested, dict):
        yield from _attributes(old_nested, new_nested, location.inside(path))


def _object_fields(
    old: Mapping[str, object], new: Mapping[str, object], location: Location
) -> Iterable[Row]:
    for field in sorted(set(old) | set(new)):
        path = location.at(field)
        if field not in new:
            yield row(location, path, "attribute_removed", before=type_label(old[field]))
        elif field not in old:
            yield row(location, path, "attribute_added", after=type_label(new[field]))
        else:
            was, now = old[field], new[field]
            if type_label(was) != type_label(now):
                yield row(
                    location,
                    path,
                    "type_changed",
                    before=type_label(was),
                    after=type_label(now),
                )
            nested_old, nested_new = object_fields(was), object_fields(now)
            if nested_old is not None and nested_new is not None:
                yield from _object_fields(nested_old, nested_new, location.inside(path))


def _nested_blocks(
    old: Mapping[str, object], new: Mapping[str, object], location: Location
) -> Iterable[Row]:
    old_blocks = _mapping(old.get("block_types"))
    new_blocks = _mapping(new.get("block_types"))
    for name in sorted(set(old_blocks) | set(new_blocks)):
        path = location.at(name)
        if name not in new_blocks:
            yield row(location, path, "block_removed", before=_nesting(old_blocks[name]))
            continue
        if name not in old_blocks:
            yield row(location, path, "block_added", after=_nesting(new_blocks[name]))
            continue
        yield from _nested_block(
            _mapping(old_blocks[name]), _mapping(new_blocks[name]), path, location
        )


def _nesting(block: object) -> str:
    """How one block nests, for an add or a remove to carry.

    The same fact ``nesting_changed`` reports for a block that survives, so every
    change about a block's shape reports the shape. It is also the fact a module
    author acts on: ``single`` is written once, ``list`` and ``set`` are repeated,
    ``map`` is labeled. The item bounds are deliberately not here — a row holds one
    value per side, and a block that arrives with a bound nobody can see is a smaller
    surprise than a row that quietly reports two things.
    """
    return str(_mapping(block).get("nesting_mode") or "")


def _nested_block(
    old: Mapping[str, object], new: Mapping[str, object], path: str, location: Location
) -> Iterable[Row]:
    if old.get("nesting_mode") != new.get("nesting_mode"):
        yield row(
            location,
            path,
            "nesting_changed",
            before=str(old.get("nesting_mode") or ""),
            after=str(new.get("nesting_mode") or ""),
        )
    for bound in ("min_items", "max_items"):
        if old.get(bound) != new.get(bound):
            yield row(
                location,
                path,
                f"{bound}_changed",
                before=str(old.get(bound) or ""),
                after=str(new.get(bound) or ""),
            )

    inner_old, inner_new = old.get("block"), new.get("block")
    if isinstance(inner_old, dict) and isinstance(inner_new, dict):
        yield from _deprecation(inner_old, inner_new, path, location, Target.BLOCK)
        yield from _block(inner_old, inner_new, location.inside(path))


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


def _mapping(value: object) -> Mapping[str, object]:
    """Treat anything that is not an object as empty, which is what absent means here."""
    return value if isinstance(value, dict) else {}
