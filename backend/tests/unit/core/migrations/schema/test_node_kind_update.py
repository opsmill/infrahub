from dataclasses import dataclass
from uuid import uuid4

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.schema.models import SchemaApplyMigrationData
from infrahub.core.migrations.schema.node_kind_update import NodeKindUpdateMigration
from infrahub.core.path import SchemaPath
from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, SchemaRoot
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from tests.helpers.schema.item import ITEM_ID, ITEM_REVISION_ID, build_item_schema_root


def _build_shelved_schema_root(revision_name: str, is_memo_shelved: bool) -> SchemaRoot:
    """Return the schema file of the generics `TestingItem` and `TestingShelved` and a memo kind.

    The memo kind always inherits `TestingItem`, and inherits `TestingShelved` too when `is_memo_shelved` is on. The
    revision attribute of `TestingItem` keeps its ID whatever its name.
    """
    return SchemaRoot(
        generics=[
            GenericSchema(
                id=ITEM_ID,
                name="Item",
                namespace="Testing",
                attributes=[
                    AttributeSchema(name="name", kind="Text"),
                    AttributeSchema(id=ITEM_REVISION_ID, name=revision_name, kind="Text"),
                ],
            ),
            GenericSchema(
                name="Shelved",
                namespace="Testing",
                attributes=[AttributeSchema(name="shelf", kind="Text")],
            ),
        ],
        nodes=[
            NodeSchema(
                name="Memo",
                namespace="Testing",
                inherit_from=["TestingItem", "TestingShelved"] if is_memo_shelved else ["TestingItem"],
            )
        ],
    )


def _process(schema_root: SchemaRoot) -> SchemaBranch:
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=schema_root)
    schema_branch.process()
    return schema_branch


@dataclass
class NewlyInheritedAttributeCase:
    name: str
    previous_schema_root: SchemaRoot
    new_schema_root: SchemaRoot
    kind_after: str
    expected_added_attribute_names: list[str]


NEWLY_INHERITED_ATTRIBUTE_CASES: list[NewlyInheritedAttributeCase] = [
    NewlyInheritedAttributeCase(
        name="kind_renamed_and_an_attribute_it_inherits_renamed_on_the_generic",
        previous_schema_root=build_item_schema_root(note_revision_name="edition"),
        new_schema_root=build_item_schema_root(
            note_name="Journal", revision_name="version", note_revision_name="edition"
        ),
        kind_after="TestingJournal",
        expected_added_attribute_names=[],
    ),
    NewlyInheritedAttributeCase(
        name="generic_added_to_the_kind_and_an_attribute_of_a_generic_it_keeps_renamed",
        previous_schema_root=_build_shelved_schema_root(revision_name="revision", is_memo_shelved=False),
        new_schema_root=_build_shelved_schema_root(revision_name="version", is_memo_shelved=True),
        kind_after="TestingMemo",
        expected_added_attribute_names=["shelf"],
    ),
    NewlyInheritedAttributeCase(
        name="kind_starts_to_inherit_a_generic",
        previous_schema_root=build_item_schema_root(note_revision_name="edition", is_note_inheriting=False),
        new_schema_root=build_item_schema_root(note_revision_name="edition"),
        kind_after="TestingNote",
        expected_added_attribute_names=["name", "revision"],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in NEWLY_INHERITED_ATTRIBUTE_CASES])
def test_a_kind_update_adds_only_the_inherited_attributes_that_continue_no_attribute_of_the_kind(
    case: NewlyInheritedAttributeCase,
) -> None:
    data = SchemaApplyMigrationData(
        branch=Branch(name="main", uuid=uuid4()),
        previous_schema=_process(schema_root=case.previous_schema_root),
        new_schema=_process(schema_root=case.new_schema_root),
        migrations=[],
        at=Timestamp(),
    )
    # The workflow receives the migration data serialized, without the private fields of the schemas.
    serialized_data = SchemaApplyMigrationData.model_validate_json(data.model_dump_json())

    migration = NodeKindUpdateMigration.from_schemas(
        schema_path=SchemaPath(path_type=SchemaPathType.NODE, schema_kind=case.kind_after),
        previous_schema=serialized_data.previous_schema,
        new_schema=serialized_data.new_schema,
    )

    assert [
        addition.schema_path.field_name for addition in migration._build_attribute_add_migrations()
    ] == case.expected_added_attribute_names
