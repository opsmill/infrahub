from infrahub.core.migrations import MIGRATION_MAP
from infrahub.core.migrations.shared import GenericAttributeMigration
from tests.helpers.schema.item import build_item_schema_branch
from tests.unit.core.schema_change.equivalence_cases_kinds import KIND_EQUIVALENCE_CASES
from tests.unit.core.schema_change.helpers import CombinedLoad, CombinedLoadCase, summarize_load_result


def _case(name: str) -> CombinedLoadCase:
    return next(case for case in KIND_EQUIVALENCE_CASES if case.name == name)


def _load_migrations(combined_load: CombinedLoad, case: CombinedLoadCase) -> list[tuple[str, str]]:
    kinds = case.owned_kinds(base_schema=combined_load.base, result_schema=combined_load.actual.schema)
    return summarize_load_result(combined_load.actual, kinds=kinds).migrations


def _build_generic_migration(
    combined_load: CombinedLoad, migration_name: str, schema_path: str
) -> GenericAttributeMigration:
    """Build one migration of the load from the schemas before and after it."""
    [load_migration] = [
        migration
        for migration in combined_load.actual.validation.migrations
        if migration.migration_name == migration_name and migration.path.get_path() == schema_path
    ]
    migration_class = MIGRATION_MAP[migration_name]
    assert migration_class is not None
    migration = migration_class.from_schemas(
        schema_path=load_migration.path, previous_schema=combined_load.base, new_schema=combined_load.actual.schema
    )
    assert isinstance(migration, GenericAttributeMigration)
    return migration


def test_a_rename_on_a_generic_creates_its_migration_on_the_generic_only(combined_load: CombinedLoad) -> None:
    case = _case("rename_attribute_on_generic")

    assert _load_migrations(combined_load, case) == [
        ("attribute.name.update", "schema/GenericrenameInterface/admin_enabled/name")
    ]


def test_a_generic_rename_skips_a_kind_that_renames_its_own_copy_in_the_same_load(combined_load: CombinedLoad) -> None:
    case = _case("rename_generic_attribute_and_overriding_copy")

    assert _load_migrations(combined_load, case) == [
        ("attribute.name.update", "schema/OverriderenameInterface/admin_enabled/name"),
        ("attribute.name.update", "schema/OverriderenamePhysicalInterface/is_up/name"),
        ("node.attribute.add", "schema/OverriderenamePhysicalInterface/admin_enabled"),
    ]
    generic_rename = _build_generic_migration(
        combined_load, "attribute.name.update", "schema/OverriderenameInterface/admin_enabled/name"
    )
    assert generic_rename.kinds_overriding_attribute == frozenset({"OverriderenamePhysicalInterface"})


def test_a_generic_attribute_removal_skips_a_kind_that_renames_its_own_copy_in_the_same_load(
    combined_load: CombinedLoad,
) -> None:
    case = _case("remove_generic_attribute_and_rename_overriding_copy")

    assert _load_migrations(combined_load, case) == [
        ("attribute.name.update", "schema/OverridedropPhysicalInterface/is_up/name"),
        ("node.attribute.remove", "schema/OverridedropInterface/enabled"),
    ]
    generic_removal = _build_generic_migration(
        combined_load, "node.attribute.remove", "schema/OverridedropInterface/enabled"
    )
    assert generic_removal.kinds_overriding_attribute == frozenset({"OverridedropPhysicalInterface"})


def test_a_generic_rename_checks_the_added_attribute_of_a_kind_that_defines_the_previous_name_only() -> None:
    previous_schema = build_item_schema_branch()
    new_schema = build_item_schema_branch(revision_name="version")

    validation = previous_schema.validate_update(other=new_schema, diff=previous_schema.diff(other=new_schema))

    assert sorted(
        (constraint.constraint_name, constraint.path.get_path()) for constraint in validation.constraints
    ) == [
        ("attribute.name.update", "schema/TestingItem/version/name"),
        ("node.attribute.add", "schema/TestingNote/version"),
    ]
