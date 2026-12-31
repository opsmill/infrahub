from dataclasses import dataclass

import pytest

from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.schema.node_attribute_add import NodeAttributeAddMigration
from infrahub.core.path import SchemaPath
from tests.helpers.schema.item import build_item_schema_branch


@dataclass
class ForcedInheritedAdditionCase:
    name: str
    has_revision_before: bool
    is_note_inheriting_before: bool
    revision_name_after: str
    note_revision_name_after: str
    memo_attribute_names_after: tuple[str, ...]
    path_kind: str
    field_name: str
    expected: bool


FORCED_INHERITED_ADDITION_CASES: list[ForcedInheritedAdditionCase] = [
    ForcedInheritedAdditionCase(
        name="renamed_attribute_of_the_generic_on_a_kind_that_defines_the_previous_name",
        has_revision_before=True,
        is_note_inheriting_before=True,
        revision_name_after="version",
        note_revision_name_after="revision",
        memo_attribute_names_after=(),
        path_kind="TestingNote",
        field_name="version",
        expected=True,
    ),
    ForcedInheritedAdditionCase(
        name="renamed_attribute_of_the_generic_on_a_kind_that_inherited_it",
        has_revision_before=True,
        is_note_inheriting_before=True,
        revision_name_after="version",
        note_revision_name_after="revision",
        memo_attribute_names_after=(),
        path_kind="TestingMemo",
        field_name="version",
        expected=False,
    ),
    ForcedInheritedAdditionCase(
        name="attribute_that_the_load_adds_to_the_generic",
        has_revision_before=False,
        is_note_inheriting_before=True,
        revision_name_after="revision",
        note_revision_name_after="revision",
        memo_attribute_names_after=(),
        path_kind="TestingMemo",
        field_name="revision",
        expected=False,
    ),
    ForcedInheritedAdditionCase(
        name="attribute_of_the_generic_on_a_kind_that_renames_its_own_attribute_with_that_name",
        has_revision_before=True,
        is_note_inheriting_before=True,
        revision_name_after="revision",
        note_revision_name_after="edition",
        memo_attribute_names_after=(),
        path_kind="TestingNote",
        field_name="revision",
        expected=True,
    ),
    ForcedInheritedAdditionCase(
        name="attribute_of_a_generic_that_the_kind_starts_to_inherit",
        has_revision_before=True,
        is_note_inheriting_before=False,
        revision_name_after="revision",
        note_revision_name_after="revision",
        memo_attribute_names_after=(),
        path_kind="TestingNote",
        field_name="name",
        expected=False,
    ),
    ForcedInheritedAdditionCase(
        name="attribute_of_a_generic_that_the_kind_starts_to_inherit_while_it_renames_its_own_attribute_with_that_name",
        has_revision_before=True,
        is_note_inheriting_before=False,
        revision_name_after="revision",
        note_revision_name_after="edition",
        memo_attribute_names_after=(),
        path_kind="TestingNote",
        field_name="revision",
        expected=True,
    ),
    ForcedInheritedAdditionCase(
        name="attribute_that_the_kind_defines_itself",
        has_revision_before=True,
        is_note_inheriting_before=True,
        revision_name_after="revision",
        note_revision_name_after="revision",
        memo_attribute_names_after=("label",),
        path_kind="TestingMemo",
        field_name="label",
        expected=False,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FORCED_INHERITED_ADDITION_CASES])
def test_an_inherited_attribute_is_added_by_the_kind_only_when_the_generic_has_no_addition_for_it(
    case: ForcedInheritedAdditionCase,
) -> None:
    previous_schema_branch = build_item_schema_branch(
        include_revision=case.has_revision_before, is_note_inheriting=case.is_note_inheriting_before
    )
    new_schema_branch = build_item_schema_branch(
        revision_name=case.revision_name_after,
        note_revision_name=case.note_revision_name_after,
        memo_attribute_names=case.memo_attribute_names_after,
    )
    schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=case.path_kind, field_name=case.field_name)

    migration = NodeAttributeAddMigration.from_schemas(
        schema_path=schema_path, previous_schema=previous_schema_branch, new_schema=new_schema_branch
    )

    assert migration.force_inherited is case.expected


def test_an_attribute_addition_on_a_generic_lists_the_kinds_that_define_the_attribute_themselves() -> None:
    previous_schema_branch = build_item_schema_branch(include_revision=False)
    new_schema_branch = build_item_schema_branch()
    schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestingItem", field_name="revision")

    migration = NodeAttributeAddMigration.from_schemas(
        schema_path=schema_path, previous_schema=previous_schema_branch, new_schema=new_schema_branch
    )

    assert migration.kinds_overriding_attribute == frozenset({"TestingNote"})
