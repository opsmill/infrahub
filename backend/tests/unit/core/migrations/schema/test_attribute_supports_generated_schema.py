from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.schema.attribute_supports_generated_schema import (
    AttributeSupportsGeneratedSchemaMigration,
)
from infrahub.core.path import SchemaPath
from tests.helpers.schema.item import build_item_schema_branch


def test_a_profile_support_migration_of_a_generic_attribute_skips_the_kinds_that_define_it_after_the_load() -> None:
    previous_schema_branch = build_item_schema_branch()
    new_schema_branch = build_item_schema_branch(memo_attribute_names=("revision",))
    schema_path = SchemaPath(
        path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestingItem", field_name="revision", property_name="read_only"
    )

    migration = AttributeSupportsGeneratedSchemaMigration.from_schemas(
        schema_path=schema_path, previous_schema=previous_schema_branch, new_schema=new_schema_branch
    )

    assert migration.kinds_overriding_attribute == frozenset({"TestingNote", "TestingMemo"})
