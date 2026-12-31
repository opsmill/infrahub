from dataclasses import dataclass

import pytest

from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.schema.attribute_name_update import AttributeNameUpdateMigration
from infrahub.core.migrations.schema.node_attribute_remove import NodeAttributeRemoveMigration
from infrahub.core.migrations.shared import GenericAttributeMigration
from infrahub.core.path import SchemaPath
from infrahub.core.schema.schema_branch import SchemaBranch
from tests.helpers.schema.item import build_item_schema_branch, build_item_schema_branch_with_generated_kinds


@pytest.fixture(scope="module")
def previous_schema_branch() -> SchemaBranch:
    return build_item_schema_branch()


@dataclass
class OverridingPathAttributeCase:
    name: str
    generic_name: str
    revision_name: str
    path_kind: str
    path_type: SchemaPathType
    field_name: str
    expected: frozenset[str]
    note_name: str = "Note"
    note_revision_name: str = "revision"
    include_note: bool = True


OVERRIDING_PATH_ATTRIBUTE_CASES: list[OverridingPathAttributeCase] = [
    OverridingPathAttributeCase(
        name="attribute_renamed_on_the_generic",
        generic_name="Item",
        revision_name="version",
        path_kind="TestingItem",
        path_type=SchemaPathType.ATTRIBUTE,
        field_name="version",
        expected=frozenset({"TestingNote"}),
    ),
    OverridingPathAttributeCase(
        name="generic_and_attribute_renamed_in_one_load",
        generic_name="Thing",
        revision_name="version",
        path_kind="TestingThing",
        path_type=SchemaPathType.ATTRIBUTE,
        field_name="version",
        expected=frozenset({"TestingNote"}),
    ),
    OverridingPathAttributeCase(
        name="attribute_no_inheriting_kind_overrides",
        generic_name="Item",
        revision_name="revision",
        path_kind="TestingItem",
        path_type=SchemaPathType.ATTRIBUTE,
        field_name="name",
        expected=frozenset(),
    ),
    OverridingPathAttributeCase(
        name="attribute_the_load_removes",
        generic_name="Item",
        revision_name="version",
        path_kind="TestingItem",
        path_type=SchemaPathType.ATTRIBUTE,
        field_name="revision",
        expected=frozenset(),
    ),
    OverridingPathAttributeCase(
        name="attribute_on_a_node_kind",
        generic_name="Item",
        revision_name="revision",
        path_kind="TestingNote",
        path_type=SchemaPathType.ATTRIBUTE,
        field_name="revision",
        expected=frozenset(),
    ),
    OverridingPathAttributeCase(
        name="overriding_kind_renames_its_own_copy_in_the_same_load",
        generic_name="Item",
        revision_name="version",
        note_revision_name="state",
        path_kind="TestingItem",
        path_type=SchemaPathType.ATTRIBUTE,
        field_name="version",
        expected=frozenset({"TestingNote"}),
    ),
    OverridingPathAttributeCase(
        name="overriding_kind_renamed_in_the_same_load",
        generic_name="Item",
        revision_name="version",
        note_name="Notice",
        path_kind="TestingItem",
        path_type=SchemaPathType.ATTRIBUTE,
        field_name="version",
        expected=frozenset({"TestingNotice"}),
    ),
    OverridingPathAttributeCase(
        name="overriding_kind_removed_in_the_same_load",
        generic_name="Item",
        revision_name="version",
        include_note=False,
        path_kind="TestingItem",
        path_type=SchemaPathType.ATTRIBUTE,
        field_name="version",
        expected=frozenset(),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in OVERRIDING_PATH_ATTRIBUTE_CASES])
def test_a_generic_attribute_rename_built_from_the_schemas_skips_the_kinds_that_override_it(
    previous_schema_branch: SchemaBranch, case: OverridingPathAttributeCase
) -> None:
    new_schema_branch = build_item_schema_branch(
        generic_name=case.generic_name,
        revision_name=case.revision_name,
        note_name=case.note_name,
        note_revision_name=case.note_revision_name,
        include_note=case.include_note,
    )
    schema_path = SchemaPath(path_type=case.path_type, schema_kind=case.path_kind, field_name=case.field_name)

    migration = AttributeNameUpdateMigration.from_schemas(
        schema_path=schema_path, previous_schema=previous_schema_branch, new_schema=new_schema_branch
    )

    assert migration.kinds_overriding_attribute == case.expected


@dataclass
class KindWithoutIdCase:
    name: str
    note_name: str
    expected: frozenset[str]


KIND_WITHOUT_ID_CASES: list[KindWithoutIdCase] = [
    KindWithoutIdCase(name="overriding_kind_keeps_its_name", note_name="Note", expected=frozenset({"TestingNote"})),
    KindWithoutIdCase(
        name="overriding_kind_renamed_in_the_same_load", note_name="Notice", expected=frozenset({"TestingNotice"})
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in KIND_WITHOUT_ID_CASES])
def test_a_generic_attribute_rename_finds_an_overriding_kind_without_an_id(case: KindWithoutIdCase) -> None:
    previous_schema_branch = build_item_schema_branch(note_has_id=False)
    new_schema_branch = build_item_schema_branch(revision_name="version", note_name=case.note_name, note_has_id=False)
    schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestingItem", field_name="version")

    migration = AttributeNameUpdateMigration.from_schemas(
        schema_path=schema_path, previous_schema=previous_schema_branch, new_schema=new_schema_branch
    )

    assert migration.kinds_overriding_attribute == case.expected


@dataclass
class GenericAttributeRemoveCase:
    name: str
    note_revision_name: str
    expected: frozenset[str]


GENERIC_ATTRIBUTE_REMOVE_CASES: list[GenericAttributeRemoveCase] = [
    GenericAttributeRemoveCase(
        name="overriding_kind_keeps_its_own_copy",
        note_revision_name="revision",
        expected=frozenset({"TestingNote"}),
    ),
    GenericAttributeRemoveCase(
        name="overriding_kind_renames_its_own_copy_in_the_same_load",
        note_revision_name="state",
        expected=frozenset({"TestingNote"}),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in GENERIC_ATTRIBUTE_REMOVE_CASES])
def test_a_generic_attribute_removal_built_from_the_schemas_skips_the_kinds_that_override_it(
    previous_schema_branch: SchemaBranch, case: GenericAttributeRemoveCase
) -> None:
    new_schema_branch = build_item_schema_branch(note_revision_name=case.note_revision_name, include_revision=False)
    schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestingItem", field_name="revision")

    migration = NodeAttributeRemoveMigration.from_schemas(
        schema_path=schema_path, previous_schema=previous_schema_branch, new_schema=new_schema_branch
    )

    assert migration.kinds_overriding_attribute == case.expected


@dataclass
class OwnAttributeAfterLoadCase:
    name: str
    migration_class: type[GenericAttributeMigration]
    is_note_inheriting_before: bool
    revision_name_after: str | None
    memo_attribute_names_after: tuple[str, ...]
    field_name: str
    expected: frozenset[str]
    note_revision_name_after: str = "revision"


OWN_ATTRIBUTE_AFTER_LOAD_CASES: list[OwnAttributeAfterLoadCase] = [
    OwnAttributeAfterLoadCase(
        name="rename_and_a_kind_with_its_own_attribute_starts_to_inherit_the_generic",
        migration_class=AttributeNameUpdateMigration,
        is_note_inheriting_before=False,
        revision_name_after="version",
        memo_attribute_names_after=(),
        field_name="version",
        expected=frozenset({"TestingNote"}),
    ),
    OwnAttributeAfterLoadCase(
        name="removal_and_a_kind_with_its_own_attribute_starts_to_inherit_the_generic",
        migration_class=NodeAttributeRemoveMigration,
        is_note_inheriting_before=False,
        revision_name_after=None,
        memo_attribute_names_after=(),
        field_name="revision",
        expected=frozenset({"TestingNote"}),
    ),
    OwnAttributeAfterLoadCase(
        name="rename_and_a_kind_that_starts_to_inherit_the_generic_renames_its_own_attribute",
        migration_class=AttributeNameUpdateMigration,
        is_note_inheriting_before=False,
        revision_name_after="version",
        note_revision_name_after="edition",
        memo_attribute_names_after=(),
        field_name="version",
        expected=frozenset({"TestingNote"}),
    ),
    OwnAttributeAfterLoadCase(
        name="removal_and_a_kind_that_starts_to_inherit_the_generic_renames_its_own_attribute",
        migration_class=NodeAttributeRemoveMigration,
        is_note_inheriting_before=False,
        revision_name_after=None,
        note_revision_name_after="edition",
        memo_attribute_names_after=(),
        field_name="revision",
        expected=frozenset({"TestingNote"}),
    ),
    OwnAttributeAfterLoadCase(
        name="removal_and_an_inheriting_kind_defines_the_attribute_itself",
        migration_class=NodeAttributeRemoveMigration,
        is_note_inheriting_before=True,
        revision_name_after=None,
        memo_attribute_names_after=("revision",),
        field_name="revision",
        expected=frozenset({"TestingNote", "TestingMemo"}),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in OWN_ATTRIBUTE_AFTER_LOAD_CASES])
def test_a_generic_attribute_migration_skips_the_kinds_that_define_the_attribute_themselves_after_the_load(
    case: OwnAttributeAfterLoadCase,
) -> None:
    previous_schema_branch = build_item_schema_branch(is_note_inheriting=case.is_note_inheriting_before)
    new_schema_branch = build_item_schema_branch(
        revision_name=case.revision_name_after or "revision",
        include_revision=case.revision_name_after is not None,
        note_revision_name=case.note_revision_name_after,
        memo_attribute_names=case.memo_attribute_names_after,
    )
    schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestingItem", field_name=case.field_name)

    migration = case.migration_class.from_schemas(
        schema_path=schema_path, previous_schema=previous_schema_branch, new_schema=new_schema_branch
    )

    assert migration.kinds_overriding_attribute == case.expected


@pytest.fixture(scope="module")
def schema_branch_with_generated_kinds() -> SchemaBranch:
    return build_item_schema_branch_with_generated_kinds()


@dataclass
class CoreGenericAttributeCase:
    name: str
    migration_class: type[GenericAttributeMigration]
    generic_kind: str
    attribute_name: str
    attribute_name_after: str | None
    generated_kind: str


CORE_GENERIC_ATTRIBUTE_CASES: list[CoreGenericAttributeCase] = [
    CoreGenericAttributeCase(
        name="profile_priority_removed",
        migration_class=NodeAttributeRemoveMigration,
        generic_kind="CoreProfile",
        attribute_name="profile_priority",
        attribute_name_after=None,
        generated_kind="ProfileTestingMemo",
    ),
    CoreGenericAttributeCase(
        name="profile_name_renamed",
        migration_class=AttributeNameUpdateMigration,
        generic_kind="CoreProfile",
        attribute_name="profile_name",
        attribute_name_after="profile_label",
        generated_kind="ProfileTestingMemo",
    ),
    CoreGenericAttributeCase(
        name="template_name_removed",
        migration_class=NodeAttributeRemoveMigration,
        generic_kind="CoreObjectTemplate",
        attribute_name="template_name",
        attribute_name_after=None,
        generated_kind="TemplateTestingMemo",
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CORE_GENERIC_ATTRIBUTE_CASES])
def test_a_core_generic_attribute_migration_skips_no_generated_kind(
    schema_branch_with_generated_kinds: SchemaBranch, case: CoreGenericAttributeCase
) -> None:
    previous_schema_branch = schema_branch_with_generated_kinds.duplicate()
    previous_generic = previous_schema_branch.get(name=case.generic_kind, duplicate=True)
    previous_generic.get_attribute(name=case.attribute_name).id = "core-generic-attribute-id"
    previous_schema_branch.set(name=case.generic_kind, schema=previous_generic)
    new_schema_branch = previous_schema_branch.duplicate()
    new_generic = new_schema_branch.get(name=case.generic_kind, duplicate=True)
    if case.attribute_name_after is None:
        new_generic.attributes = [
            attribute for attribute in new_generic.attributes if attribute.name != case.attribute_name
        ]
    else:
        new_generic.get_attribute(name=case.attribute_name).name = case.attribute_name_after
    new_schema_branch.set(name=case.generic_kind, schema=new_generic)
    schema_path = SchemaPath(
        path_type=SchemaPathType.ATTRIBUTE,
        schema_kind=case.generic_kind,
        field_name=case.attribute_name_after or case.attribute_name,
    )

    migration = case.migration_class.from_schemas(
        schema_path=schema_path, previous_schema=previous_schema_branch, new_schema=new_schema_branch
    )

    assert case.generated_kind in new_generic.used_by
    assert migration.kinds_overriding_attribute == frozenset()
