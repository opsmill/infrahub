from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.schema.node_uniqueness_constraints_update import NodeUniquenessConstraintsUpdateMigration
from infrahub.core.path import SchemaPath
from tests.helpers.schema.item import build_item_schema_branch


def test_a_uniqueness_constraints_migration_of_a_generic_lists_the_kinds_that_define_each_attribute_after_the_load() -> (
    None
):
    previous_schema_branch = build_item_schema_branch()
    new_schema_branch = build_item_schema_branch(memo_attribute_names=("revision",))
    schema_path = SchemaPath(
        path_type=SchemaPathType.NODE, schema_kind="TestingItem", field_name="uniqueness_constraints"
    )

    migration = NodeUniquenessConstraintsUpdateMigration.from_schemas(
        schema_path=schema_path, previous_schema=previous_schema_branch, new_schema=new_schema_branch
    )

    assert migration.kinds_overriding_attributes == {
        "name": frozenset(),
        "revision": frozenset({"TestingNote", "TestingMemo"}),
    }
