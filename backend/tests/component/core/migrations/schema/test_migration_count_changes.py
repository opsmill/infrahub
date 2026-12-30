"""A schema migration counts, before it runs, the nodes it changes and the values it deletes, per kind.

Every test counts with the migration, checks that the count wrote nothing, runs the migration, then compares
the count with a value computed from the data set and with what the write changed and deleted.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import BranchSupportType, SchemaPathType
from infrahub.core.migrations import MIGRATION_MAP
from infrahub.core.migrations.query.selection import MigrationKindCount
from infrahub.core.migrations.schema.attribute_kind_update import AttributeKindUpdateMigration
from infrahub.core.migrations.schema.attribute_name_update import AttributeNameUpdateMigration
from infrahub.core.migrations.schema.attribute_supports_generated_schema import (
    AttributeSupportsGeneratedSchemaMigration,
)
from infrahub.core.migrations.schema.node_attribute_add import NodeAttributeAddMigration
from infrahub.core.migrations.schema.node_attribute_remove import NodeAttributeRemoveMigration
from infrahub.core.migrations.schema.node_kind_update import NodeKindUpdateMigration
from infrahub.core.migrations.schema.node_relationship_remove import NodeRelationshipRemoveMigration
from infrahub.core.migrations.schema.node_remove import NodeRemoveMigration
from infrahub.core.migrations.schema.node_uniqueness_constraints_update import (
    NodeUniquenessConstraintsUpdateMigration,
)
from infrahub.core.migrations.shared import MigrationInput, SchemaMigration
from infrahub.core.path import SchemaPath
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, SchemaRoot
from infrahub.core.schema.definitions.core.template import core_object_component_template, core_object_template
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from tests.component.core.migrations.schema.selection_dataset import (
    BEACON_KIND,
    EMPTY_KIND,
    GADGET_KIND,
    WIDGET_KIND,
    SelectionDataset,
    build_attribute_add_migration,
    build_attribute_migration,
    build_node_kind_update_migration,
    build_node_remove_migration,
    build_relationship_remove_params,
    changed_node_ids,
    deleted_item_counts,
    load_selection_dataset,
    population,
)
from tests.helpers.nodes import create_node

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

PROFILE_WIDGET_KIND = f"Profile{WIDGET_KIND}"
TEMPLATE_WIDGET_KIND = f"Template{WIDGET_KIND}"

DEVICE_KIND = "CountDevice"
PROFILE_DEVICE_KIND = f"Profile{DEVICE_KIND}"
TEMPLATE_DEVICE_KIND = f"Template{DEVICE_KIND}"

COUNT_DEVICE = NodeSchema(
    name="Device",
    namespace="Count",
    generate_profile=True,
    generate_template=True,
    attributes=[
        AttributeSchema(name="name", kind="Text", unique=True),
        AttributeSchema(name="serial", kind="Text", optional=True),
        AttributeSchema(name="asset_tag", kind="Text", optional=True),
        AttributeSchema(name="rack_unit", kind="Number", optional=True),
        AttributeSchema(name="chassis_code", kind="Text", optional=True),
        AttributeSchema(name="console_port", kind="Text", optional=True),
    ],
)


async def count_then_execute(
    db: InfrahubDatabase,
    migration: SchemaMigration,
    branch: Branch,
    kinds: list[str],
    deleted_edge_type: str | None = None,
) -> tuple[MigrationKindCount, ...]:
    """Count the changes of the migration, run it, and return the count once it matches what the write did.

    The changes are read for every kind in `kinds`. With `deleted_edge_type`, the deleted count of each kind must
    equal the number of items its nodes lost over the edges of that type; without it, every deleted count must be 0.
    """
    at = Timestamp()
    migration_input = MigrationInput(
        db=db, at=at, new_schema_branch=registry.schema.get_schema_branch(name=branch.name)
    )

    kind_counts = await migration.count_changes(migration_input=migration_input, branch=branch)
    assert await changed_node_ids(db=db, kinds=kinds, at=at) == {}, "the count changed the graph"

    result = await migration.execute(migration_input=migration_input, branch=branch)
    assert result.errors == []

    changed = {kind: len(ids) for kind, ids in (await changed_node_ids(db=db, kinds=kinds, at=at)).items()}
    counted = {kind_count.kind: kind_count.node_count for kind_count in kind_counts}
    assert counted == changed, f"counted {counted}, the write changed {changed}"

    deleted: dict[str, int] = {}
    if deleted_edge_type is not None:
        deleted = await deleted_item_counts(db=db, kinds=kinds, at=at, edge_type=deleted_edge_type)
    counted_deleted = {
        kind_count.kind: kind_count.deleted_count for kind_count in kind_counts if kind_count.deleted_count
    }
    assert counted_deleted == deleted, f"counted {counted_deleted} deleted, the write deleted {deleted}"

    await verify_graph(db=db)
    return kind_counts


def _attribute_kind_stored_the_same_way(branch: Branch) -> SchemaMigration:
    return build_attribute_migration(AttributeKindUpdateMigration, branch, WIDGET_KIND, "color", kind="URL")


def _attribute_with_unchanged_profile_and_template_support(branch: Branch) -> SchemaMigration:
    return build_attribute_migration(
        AttributeSupportsGeneratedSchemaMigration, branch, WIDGET_KIND, "color", description="The color"
    )


def _inherited_attribute_add(branch: Branch) -> SchemaMigration:
    size = AttributeSchema(name="size", kind="Text", optional=True, inherited=True)
    return build_attribute_add_migration(NodeAttributeAddMigration, branch, WIDGET_KIND, size)


def _relationship_that_the_peer_still_declares(branch: Branch) -> SchemaMigration:
    schema = registry.schema.get_schema_branch(name=branch.name)
    new_widget = schema.get(name=WIDGET_KIND)
    new_widget.relationships = [rel for rel in new_widget.relationships if rel.name != "gadget"]
    return NodeRelationshipRemoveMigration(
        previous_node_schema=schema.get(name=WIDGET_KIND),
        new_node_schema=new_widget,
        schema_path=SchemaPath(path_type=SchemaPathType.RELATIONSHIP, schema_kind=WIDGET_KIND, field_name="gadget"),
    )


def _uniqueness_constraints_without_a_profile_support_change(branch: Branch) -> SchemaMigration:
    schema = registry.schema.get_schema_branch(name=branch.name)
    return _uniqueness_constraints_migration(
        previous_node=schema.get_node(name=WIDGET_KIND), new_node=schema.get_node(name=WIDGET_KIND)
    )


def _kind_update_of_a_kind_without_nodes(branch: Branch) -> SchemaMigration:
    return build_node_kind_update_migration(branch, EMPTY_KIND, name="Vacant")


def _removal_of_a_kind_without_nodes(branch: Branch) -> SchemaMigration:
    return build_node_remove_migration(branch, EMPTY_KIND)


def _uniqueness_constraints_migration(previous_node: NodeSchema, new_node: NodeSchema) -> SchemaMigration:
    return NodeUniquenessConstraintsUpdateMigration(
        previous_node_schema=previous_node,
        new_node_schema=new_node,
        schema_path=SchemaPath(
            path_type=SchemaPathType.NODE,
            schema_kind=new_node.kind,
            field_name="uniqueness_constraints",
            property_name="uniqueness_constraints",
        ),
    )


@dataclass
class NothingToChangeCase:
    name: str
    build: Callable[[Branch], SchemaMigration]


NOTHING_TO_CHANGE_CASES: list[NothingToChangeCase] = [
    NothingToChangeCase(name="attribute-kind-stored-the-same-way", build=_attribute_kind_stored_the_same_way),
    NothingToChangeCase(
        name="attribute-with-unchanged-profile-and-template-support",
        build=_attribute_with_unchanged_profile_and_template_support,
    ),
    NothingToChangeCase(name="inherited-attribute-add", build=_inherited_attribute_add),
    NothingToChangeCase(
        name="relationship-that-the-peer-still-declares", build=_relationship_that_the_peer_still_declares
    ),
    NothingToChangeCase(
        name="uniqueness-constraints-without-a-profile-support-change",
        build=_uniqueness_constraints_without_a_profile_support_change,
    ),
    NothingToChangeCase(name="kind-update-of-a-kind-without-nodes", build=_kind_update_of_a_kind_without_nodes),
    NothingToChangeCase(name="removal-of-a-kind-without-nodes", build=_removal_of_a_kind_without_nodes),
]


class TestMigrationCountChanges:
    """The count of each migration on one data set.

    The tests share the data set and run in order: the ones that change nothing come first, and each of the
    others changes an attribute, a relationship or a kind that no later test reads.
    """

    @pytest.fixture(scope="class")
    async def dataset(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, node_group_schema_scope_class: None
    ) -> SelectionDataset:
        return await load_selection_dataset(db=db, default_branch=default_branch_scope_class)

    @pytest.mark.parametrize("case", NOTHING_TO_CHANGE_CASES, ids=lambda case: case.name)
    async def test_migration_with_nothing_to_change_has_no_entry(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: SelectionDataset,
        case: NothingToChangeCase,
    ) -> None:
        kind_counts = await count_then_execute(
            db=db,
            migration=case.build(default_branch_scope_class),
            branch=default_branch_scope_class,
            kinds=[*population(WIDGET_KIND), *population(EMPTY_KIND), GADGET_KIND],
        )

        assert kind_counts == ()

    async def test_attribute_kind_update_counts_the_nodes_whose_value_is_stored_again(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, dataset: SelectionDataset
    ) -> None:
        migration = build_attribute_migration(
            AttributeKindUpdateMigration, default_branch_scope_class, WIDGET_KIND, "color", kind="TextArea"
        )

        kind_counts = await count_then_execute(
            db=db, migration=migration, branch=default_branch_scope_class, kinds=population(WIDGET_KIND)
        )

        assert kind_counts == (
            MigrationKindCount(kind=PROFILE_WIDGET_KIND, node_count=1, deleted_count=0),
            MigrationKindCount(kind=WIDGET_KIND, node_count=3, deleted_count=0),
            MigrationKindCount(kind=TEMPLATE_WIDGET_KIND, node_count=1, deleted_count=0),
        )

    async def test_attribute_rename_counts_the_nodes_and_deletes_nothing(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, dataset: SelectionDataset
    ) -> None:
        migration = build_attribute_migration(
            AttributeNameUpdateMigration, default_branch_scope_class, GADGET_KIND, "name", name="label"
        )

        kind_counts = await count_then_execute(
            db=db, migration=migration, branch=default_branch_scope_class, kinds=population(GADGET_KIND)
        )

        assert kind_counts == (MigrationKindCount(kind=GADGET_KIND, node_count=2, deleted_count=0),)

    async def test_attribute_add_counts_the_nodes_that_get_the_attribute(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, dataset: SelectionDataset
    ) -> None:
        size = AttributeSchema(name="size", kind="Text", optional=True, branch=BranchSupportType.AWARE)
        migration = build_attribute_add_migration(
            NodeAttributeAddMigration, default_branch_scope_class, WIDGET_KIND, size
        )

        kind_counts = await count_then_execute(
            db=db, migration=migration, branch=default_branch_scope_class, kinds=population(WIDGET_KIND)
        )

        assert kind_counts == (
            MigrationKindCount(kind=PROFILE_WIDGET_KIND, node_count=1, deleted_count=0),
            MigrationKindCount(kind=WIDGET_KIND, node_count=3, deleted_count=0),
            MigrationKindCount(kind=TEMPLATE_WIDGET_KIND, node_count=1, deleted_count=0),
        )

    async def test_attribute_remove_counts_the_attribute_values_it_deletes(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, dataset: SelectionDataset
    ) -> None:
        migration = build_attribute_migration(
            NodeAttributeRemoveMigration, default_branch_scope_class, BEACON_KIND, "serial"
        )

        kind_counts = await count_then_execute(
            db=db,
            migration=migration,
            branch=default_branch_scope_class,
            kinds=population(BEACON_KIND),
            deleted_edge_type="HAS_ATTRIBUTE",
        )

        assert kind_counts == (MigrationKindCount(kind=BEACON_KIND, node_count=2, deleted_count=2),)

    async def test_relationship_remove_counts_one_deleted_value_for_each_peer(
        self, db: InfrahubDatabase, dataset: SelectionDataset
    ) -> None:
        # On the branch g1 is the peer of w1, and g2 is the peer of w5 and w6.
        migration, _ = build_relationship_remove_params(dataset.branch, GADGET_KIND, "widgets")

        kind_counts = await count_then_execute(
            db=db,
            migration=migration,
            branch=dataset.branch,
            kinds=population(GADGET_KIND),
            deleted_edge_type="IS_RELATED",
        )

        assert kind_counts == (MigrationKindCount(kind=GADGET_KIND, node_count=2, deleted_count=3),)

    async def test_node_kind_update_counts_the_nodes_of_the_previous_kind(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, dataset: SelectionDataset
    ) -> None:
        migration = build_node_kind_update_migration(default_branch_scope_class, BEACON_KIND, name="Lighthouse")

        kind_counts = await count_then_execute(
            db=db, migration=migration, branch=default_branch_scope_class, kinds=population(BEACON_KIND)
        )

        assert kind_counts == (MigrationKindCount(kind=BEACON_KIND, node_count=2, deleted_count=0),)

    async def test_node_remove_counts_each_node_once_across_its_queries(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, dataset: SelectionDataset
    ) -> None:
        migration = build_node_remove_migration(default_branch_scope_class, WIDGET_KIND)

        kind_counts = await count_then_execute(
            db=db,
            migration=migration,
            branch=default_branch_scope_class,
            kinds=population(WIDGET_KIND),
            deleted_edge_type="IS_PART_OF",
        )

        assert kind_counts == (
            MigrationKindCount(kind=PROFILE_WIDGET_KIND, node_count=1, deleted_count=1),
            MigrationKindCount(kind=WIDGET_KIND, node_count=3, deleted_count=3),
            MigrationKindCount(kind=TEMPLATE_WIDGET_KIND, node_count=1, deleted_count=1),
        )


class TestMigrationCountOfProfileAndTemplateValues:
    """The count of the migrations that delete the values of profiles and templates.

    12 devices, 3 profiles and 2 templates set `serial`, `asset_tag`, `rack_unit`, `chassis_code` and
    `console_port`. The tests share them and each test removes other attributes from the profiles and templates.
    """

    @pytest.fixture(scope="class")
    async def devices(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, node_group_schema_scope_class: None
    ) -> None:
        branch = default_branch_scope_class
        registry.schema.register_schema(
            schema=SchemaRoot(generics=[core_object_template, core_object_component_template]), branch=branch.name
        )
        registry.schema.register_schema(schema=SchemaRoot(nodes=[COUNT_DEVICE.duplicate()]), branch=branch.name)
        values = {
            "serial": "SN-1",
            "asset_tag": "tag-1",
            "rack_unit": 2,
            "chassis_code": "chassis-1",
            "console_port": "port-1",
        }
        for index in range(12):
            await create_node(db=db, branch=branch, kind=DEVICE_KIND, name=f"device-{index}", **values)
        for index in range(3):
            await create_node(db=db, branch=branch, kind=PROFILE_DEVICE_KIND, profile_name=f"profile-{index}", **values)
        for index in range(2):
            await create_node(
                db=db, branch=branch, kind=TEMPLATE_DEVICE_KIND, template_name=f"template-{index}", **values
            )

    async def test_unique_attribute_counts_the_profile_and_template_values_and_no_device(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, devices: None
    ) -> None:
        migration = build_attribute_migration(
            AttributeSupportsGeneratedSchemaMigration,
            default_branch_scope_class,
            DEVICE_KIND,
            "serial",
            unique=True,
        )

        kind_counts = await count_then_execute(
            db=db,
            migration=migration,
            branch=default_branch_scope_class,
            kinds=population(DEVICE_KIND),
            deleted_edge_type="HAS_ATTRIBUTE",
        )

        assert kind_counts == (
            MigrationKindCount(kind=PROFILE_DEVICE_KIND, node_count=3, deleted_count=3),
            MigrationKindCount(kind=TEMPLATE_DEVICE_KIND, node_count=2, deleted_count=2),
        )

    async def test_read_only_attribute_counts_the_profile_and_template_values(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, devices: None
    ) -> None:
        migration = build_attribute_migration(
            AttributeSupportsGeneratedSchemaMigration,
            default_branch_scope_class,
            DEVICE_KIND,
            "asset_tag",
            read_only=True,
        )

        kind_counts = await count_then_execute(
            db=db,
            migration=migration,
            branch=default_branch_scope_class,
            kinds=population(DEVICE_KIND),
            deleted_edge_type="HAS_ATTRIBUTE",
        )

        assert kind_counts == (
            MigrationKindCount(kind=PROFILE_DEVICE_KIND, node_count=3, deleted_count=3),
            MigrationKindCount(kind=TEMPLATE_DEVICE_KIND, node_count=2, deleted_count=2),
        )

    async def test_uniqueness_constraint_counts_the_profile_values_of_its_attribute(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, devices: None
    ) -> None:
        schema = registry.schema.get_schema_branch(name=default_branch_scope_class.name)
        new_device = schema.get_node(name=DEVICE_KIND)
        new_device.uniqueness_constraints = [["rack_unit__value"]]
        migration = _uniqueness_constraints_migration(
            previous_node=schema.get_node(name=DEVICE_KIND), new_node=new_device
        )

        kind_counts = await count_then_execute(
            db=db,
            migration=migration,
            branch=default_branch_scope_class,
            kinds=population(DEVICE_KIND),
            deleted_edge_type="HAS_ATTRIBUTE",
        )

        assert kind_counts == (MigrationKindCount(kind=PROFILE_DEVICE_KIND, node_count=3, deleted_count=3),)

    async def test_uniqueness_constraint_on_two_attributes_counts_the_profile_values_of_both(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, devices: None
    ) -> None:
        schema = registry.schema.get_schema_branch(name=default_branch_scope_class.name)
        new_device = schema.get_node(name=DEVICE_KIND)
        new_device.uniqueness_constraints = [["chassis_code__value", "console_port__value"]]
        migration = _uniqueness_constraints_migration(
            previous_node=schema.get_node(name=DEVICE_KIND), new_node=new_device
        )

        kind_counts = await count_then_execute(
            db=db,
            migration=migration,
            branch=default_branch_scope_class,
            kinds=population(DEVICE_KIND),
            deleted_edge_type="HAS_ATTRIBUTE",
        )

        assert kind_counts == (MigrationKindCount(kind=PROFILE_DEVICE_KIND, node_count=3, deleted_count=6),)

    async def test_kind_update_counts_the_nodes_that_get_a_newly_inherited_attribute(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, devices: None
    ) -> None:
        branch = default_branch_scope_class
        schema = registry.schema.get_schema_branch(name=branch.name)
        previous_device = schema.get_node(name=DEVICE_KIND)
        asset = GenericSchema(
            name="Asset",
            namespace="Count",
            branch=BranchSupportType.AWARE,
            attributes=[AttributeSchema(name="status", kind="Text", default_value="active", optional=True)],
        )
        registry.schema.set(name=asset.kind, schema=asset, branch=branch.name)
        inheriting_device = schema.get_node(name=DEVICE_KIND)
        inheriting_device.inherit_from = [*inheriting_device.inherit_from, asset.kind]
        registry.schema.set(name=DEVICE_KIND, schema=inheriting_device, branch=branch.name)
        registry.schema.process_schema_branch(name=branch.name)
        migration = NodeKindUpdateMigration(
            previous_node_schema=previous_device,
            new_node_schema=registry.schema.get(name=DEVICE_KIND, branch=branch.name, duplicate=False),
            schema_path=SchemaPath(
                path_type=SchemaPathType.ATTRIBUTE, schema_kind=DEVICE_KIND, field_name="inherit_from"
            ),
        )

        kind_counts = await count_then_execute(db=db, migration=migration, branch=branch, kinds=population(DEVICE_KIND))

        # The devices are selected by the kind update and by the attribute addition, and counted once.
        assert kind_counts == (
            MigrationKindCount(kind=DEVICE_KIND, node_count=12, deleted_count=0),
            MigrationKindCount(kind=PROFILE_DEVICE_KIND, node_count=3, deleted_count=0),
            MigrationKindCount(kind=TEMPLATE_DEVICE_KIND, node_count=2, deleted_count=0),
        )


@dataclass(frozen=True)
class CountCase:
    name: str
    """The name of the test of this module that counts the changes of the migration class on data it changes."""

    migration_class: type[SchemaMigration]


COUNT_CASES: list[CountCase] = [
    CountCase(name="test_node_remove_counts_each_node_once_across_its_queries", migration_class=NodeRemoveMigration),
    CountCase(
        name="test_attribute_add_counts_the_nodes_that_get_the_attribute", migration_class=NodeAttributeAddMigration
    ),
    CountCase(
        name="test_attribute_remove_counts_the_attribute_values_it_deletes",
        migration_class=NodeAttributeRemoveMigration,
    ),
    CountCase(
        name="test_node_kind_update_counts_the_nodes_of_the_previous_kind", migration_class=NodeKindUpdateMigration
    ),
    CountCase(
        name="test_relationship_remove_counts_one_deleted_value_for_each_peer",
        migration_class=NodeRelationshipRemoveMigration,
    ),
    CountCase(
        name="test_uniqueness_constraint_counts_the_profile_values_of_its_attribute",
        migration_class=NodeUniquenessConstraintsUpdateMigration,
    ),
    CountCase(
        name="test_attribute_rename_counts_the_nodes_and_deletes_nothing",
        migration_class=AttributeNameUpdateMigration,
    ),
    CountCase(
        name="test_attribute_kind_update_counts_the_nodes_whose_value_is_stored_again",
        migration_class=AttributeKindUpdateMigration,
    ),
    CountCase(
        name="test_unique_attribute_counts_the_profile_and_template_values_and_no_device",
        migration_class=AttributeSupportsGeneratedSchemaMigration,
    ),
]


def test_every_migration_class_has_a_count_case() -> None:
    test_names = {
        name
        for test_class in (TestMigrationCountChanges, TestMigrationCountOfProfileAndTemplateValues)
        for name in vars(test_class)
    }

    assert {case.migration_class for case in COUNT_CASES} == {
        migration_class for migration_class in MIGRATION_MAP.values() if migration_class is not None
    }
    assert [case.name for case in COUNT_CASES if case.name not in test_names] == []
