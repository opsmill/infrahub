from collections.abc import Sequence

from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, SchemaRoot, core_models, internal_schema
from infrahub.core.schema.schema_branch import SchemaBranch

ITEM_ID = "item-generic-id"
ITEM_REVISION_ID = "item-revision-attribute-id"
NOTE_ID = "note-node-id"
NOTE_REVISION_ID = "note-revision-attribute-id"


def build_item_schema_root(
    generic_name: str = "Item",
    revision_name: str = "revision",
    note_name: str = "Note",
    note_revision_name: str = "revision",
    include_note: bool = True,
    include_revision: bool = True,
    note_has_id: bool = True,
    is_note_inheriting: bool = True,
    memo_attribute_names: Sequence[str] = (),
) -> SchemaRoot:
    """Return the schema file of a generic and two kinds that inherit it.

    By default the schema file holds the generic `TestingItem` with the attributes `name` and `revision`, the kind
    `TestingNote` that defines its own `revision`, and the kind `TestingMemo` that defines no attribute. The generic,
    the note kind and their revision attributes keep their IDs whatever their names, so two calls with different
    arguments give the schema before and after a load that renames or removes them. With `note_has_id` off, the note
    kind has no ID, so a kind that a load renames cannot be matched with its name before the load. With
    `is_note_inheriting` off, the note kind does not inherit the generic. `memo_attribute_names` are the attributes
    that the memo kind defines itself.
    """
    generic_kind = f"Testing{generic_name}"
    generic_attributes = [AttributeSchema(name="name", kind="Text")]
    if include_revision:
        generic_attributes.append(AttributeSchema(id=ITEM_REVISION_ID, name=revision_name, kind="Text"))
    nodes = [
        NodeSchema(
            name="Memo",
            namespace="Testing",
            inherit_from=[generic_kind],
            attributes=[AttributeSchema(name=attribute_name, kind="Text") for attribute_name in memo_attribute_names],
        )
    ]
    if include_note:
        nodes.insert(
            0,
            NodeSchema(
                id=NOTE_ID if note_has_id else None,
                name=note_name,
                namespace="Testing",
                inherit_from=[generic_kind] if is_note_inheriting else [],
                attributes=[AttributeSchema(id=NOTE_REVISION_ID, name=note_revision_name, kind="Text")],
            ),
        )
    return SchemaRoot(
        generics=[
            GenericSchema(
                id=ITEM_ID,
                name=generic_name,
                namespace="Testing",
                attributes=generic_attributes,
            )
        ],
        nodes=nodes,
    )


def build_item_schema_branch(
    generic_name: str = "Item",
    revision_name: str = "revision",
    note_name: str = "Note",
    note_revision_name: str = "revision",
    include_note: bool = True,
    include_revision: bool = True,
    note_has_id: bool = True,
    is_note_inheriting: bool = True,
    memo_attribute_names: Sequence[str] = (),
) -> SchemaBranch:
    """Return the processed schema of the schema file that the same arguments give."""
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(
        schema=build_item_schema_root(
            generic_name=generic_name,
            revision_name=revision_name,
            note_name=note_name,
            note_revision_name=note_revision_name,
            include_note=include_note,
            include_revision=include_revision,
            note_has_id=note_has_id,
            is_note_inheriting=is_note_inheriting,
            memo_attribute_names=memo_attribute_names,
        )
    )
    schema_branch.process()
    return schema_branch


def build_item_schema_branch_with_generated_kinds() -> SchemaBranch:
    """Return the processed schema of the default schema file on top of the core schema, with an object template kind for each kind.

    The schema holds the profile kind and the template kind that processing generates for each kind of the schema file.
    """
    schema_root = build_item_schema_root()
    for node_schema in schema_root.nodes:
        node_schema.generate_template = True
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=SchemaRoot(**internal_schema))
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    schema_branch.load_schema(schema=schema_root)
    schema_branch.process()
    return schema_branch
