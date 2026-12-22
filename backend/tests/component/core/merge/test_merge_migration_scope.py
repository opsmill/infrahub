"""The nodes of the default branch that each migration of a merge reaches."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.query.selection import MigrationKindCount
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT, SCHEMA_CHANGE_STEPS_MAX_LIMIT
from infrahub.core.schema_change.enums import SchemaChangeStepDirection
from infrahub.core.schema_change.factory import build_before_merge_result_repository, build_schema_change_history_reader
from infrahub.database.validation import verify_graph
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.db_validation import assert_attribute_path_status, open_relationship_edge_statuses
from tests.helpers.schema_load import kind_definition, schema_file, store_default_branch_schema
from tests.node_creation import create_and_save

from .helpers import (
    MergeMigrationCount,
    merge_branch,
    merge_with_the_components_of_a_merge,
    read_merge_migration_counts,
)

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

USER_ID = "merge-user"
DEVICE = "TestingDevice"
PORT = "TestingPort"
SCRATCH = "TestingScratch"
SITE = "TestingSite"
ZONE = "TestingZone"
RACK = "TestingRack"
TAG = "TestingTag"
RACK_TAGS_IDENTIFIER = "rack__tag"

NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
CODE: dict[str, Any] = {"name": "code", "kind": "Text", "optional": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
TAGS: dict[str, Any] = {
    "name": "tags",
    "peer": TAG,
    "cardinality": "many",
    "optional": True,
    "identifier": RACK_TAGS_IDENTIFIER,
}


@dataclass(frozen=True)
class MigrationScopeDataset:
    """The rack `x1`, the tag `t1` and the zone `z1`, which the default branch holds before any branch, and no rack has a tag."""

    rack_id: str
    tag_id: str
    zone_id: str


async def _planned_field_counts(db: InfrahubDatabase, branch: Branch) -> dict[str, tuple[MigrationKindCount, ...]]:
    impact = await build_before_merge_result_repository(db=db).get(branch=branch.name)
    assert impact is not None
    reader = build_schema_change_history_reader(db=db)
    pages = await reader.list_impact_steps(impact_ids=[impact.uuid], limit=SCHEMA_CHANGE_STEPS_MAX_LIMIT, offset=0)
    steps = pages[impact.uuid].steps
    migrations = await reader.list_migrations(
        step_ids=[step.uuid for step in steps], limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT, offset=0
    )
    counts: dict[str, tuple[MigrationKindCount, ...]] = {}
    for step in steps:
        for entry in migrations[step.uuid].migrations:
            migration = entry.migration
            assert migration.kind_counts_unknown_reason is None
            assert migration.field_name is not None
            assert migration.field_name not in counts
            counts[migration.field_name] = migration.kind_counts
    return counts


@pytest.mark.usefixtures("pinned_merge_failure_grace_period")
class TestNodesThatTheMigrationsOfAMergeReach:
    """Each scenario creates a branch of its own from the default branch after the preceding merges."""

    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> MigrationScopeDataset:
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
        await load_schema_file(
            db=db,
            branch=default_branch_scope_class,
            schema_file=schema_file(
                kind_definition("Device", attributes=[NAME]),
                kind_definition("Port", attributes=[NAME, CODE]),
                kind_definition("Scratch", attributes=[NAME], branch="local"),
                kind_definition("Site", attributes=[NAME], branch="agnostic"),
                kind_definition("Tag", attributes=[NAME]),
                kind_definition("Rack", attributes=[NAME], relationships=(TAGS,)),
                kind_definition("Zone", attributes=[NAME, CODE], branch="agnostic"),
            ),
        )
        await create_and_save(db=db, branch=default_branch_scope_class, schema=DEVICE, name="d1")
        await create_and_save(db=db, branch=default_branch_scope_class, schema=SCRATCH, name="s1")
        await create_and_save(db=db, branch=default_branch_scope_class, schema=SITE, name="p1")
        rack = await create_and_save(db=db, branch=default_branch_scope_class, schema=RACK, name="x1")
        tag = await create_and_save(db=db, branch=default_branch_scope_class, schema=TAG, name="t1")
        zone = await create_and_save(db=db, branch=default_branch_scope_class, schema=ZONE, name="z1", code="A")
        return MigrationScopeDataset(rack_id=rack.id, tag_id=tag.id, zone_id=zone.id)

    async def test_attributes_added_on_a_branch_reach_every_node_for_branch_local_data_and_the_created_nodes_otherwise(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: MigrationScopeDataset,
        dependency_provider: Provider,
    ) -> None:
        branch = await create_branch(branch_name="every-branch-support", db=db)
        default_value: dict[str, Any] = {"kind": "Text", "optional": True, "default_value": "n/a"}
        await load_schema_file(
            db=db,
            branch=branch,
            schema_file=schema_file(
                kind_definition("Device", attributes=[NAME, {"name": "draft", "branch": "local", **default_value}]),
                kind_definition("Scratch", attributes=[NAME, {"name": "note", **default_value}], branch="local"),
                kind_definition("Site", attributes=[NAME, {"name": "region", **default_value}], branch="agnostic"),
            ),
        )
        await create_and_save(db=db, branch=branch, schema=DEVICE, name="d3")
        await create_and_save(db=db, branch=branch, schema=SCRATCH, name="s3")
        await create_and_save(db=db, branch=branch, schema=SITE, name="p3")
        await create_and_save(db=db, branch=default_branch_scope_class, schema=DEVICE, name="d2")
        await create_and_save(db=db, branch=default_branch_scope_class, schema=SCRATCH, name="s2")
        await create_and_save(db=db, branch=default_branch_scope_class, schema=SITE, name="p2")
        await load_schema_file(
            db=db,
            branch=default_branch_scope_class,
            schema_file=schema_file(
                kind_definition("Site", attributes=[NAME, {"name": "timezone", **default_value}], branch="agnostic")
            ),
        )

        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        assert await _planned_field_counts(db=db, branch=branch) == {
            "timezone": (),
            "draft": (MigrationKindCount(kind=DEVICE, node_count=3, deleted_count=0),),
            "note": (MigrationKindCount(kind=SCRATCH, node_count=2, deleted_count=0),),
            "region": (MigrationKindCount(kind=SITE, node_count=1, deleted_count=0),),
        }
        assert await read_merge_migration_counts(db=db, branch_name=branch.name) == [
            # The load on the default branch had already reached the site that the branch created, which every branch reads.
            MergeMigrationCount(
                SchemaChangeStepDirection.DEFAULT_ON_BRANCH, "node.attribute.add", "schema/TestingSite/timezone", 0
            ),
            # Every device: no merge copies the data that only its branch holds.
            MergeMigrationCount(
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                "node.attribute.add",
                "schema/TestingDevice/draft",
                3,
                step_position=1,
            ),
            # Every node of a kind whose data only its branch holds.
            MergeMigrationCount(
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                "node.attribute.add",
                "schema/TestingScratch/note",
                2,
                step_position=1,
            ),
            # The site that the default branch created after the branch was created.
            MergeMigrationCount(
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                "node.attribute.add",
                "schema/TestingSite/region",
                1,
                step_position=1,
            ),
        ]

    async def test_relationship_that_the_branch_removed_is_closed_on_a_node_that_the_default_branch_related_after_the_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: MigrationScopeDataset,
        dependency_provider: Provider,
    ) -> None:
        inherited = await create_and_save(
            db=db, branch=default_branch_scope_class, schema=RACK, name="x2", tags=[dataset.tag_id]
        )
        branch = await create_branch(branch_name="rack-tags-removed", db=db)
        assert await open_relationship_edge_statuses(
            db=db, node_id=inherited.id, identifier=RACK_TAGS_IDENTIFIER, branch_name=default_branch_scope_class.name
        ) == ["active"]
        await load_schema_file(
            db=db,
            branch=branch,
            schema_file=schema_file(
                kind_definition("Rack", attributes=[NAME], relationships=({**TAGS, "state": "absent"},))
            ),
        )
        rack = await NodeManager.get_one(
            db=db, branch=default_branch_scope_class, id=dataset.rack_id, raise_on_error=True
        )
        await rack.get_relationship("tags").update(db=db, data=[dataset.tag_id])
        await rack.save(db=db)

        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        assert await _planned_field_counts(db=db, branch=branch) == {
            "tags": (MigrationKindCount(kind=RACK, node_count=1, deleted_count=1),),
        }
        assert await read_merge_migration_counts(db=db, branch_name=branch.name) == [
            MergeMigrationCount(
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT, "node.relationship.remove", "schema/TestingRack/tags", 1
            )
        ]
        assert (
            await open_relationship_edge_statuses(
                db=db,
                node_id=inherited.id,
                identifier=RACK_TAGS_IDENTIFIER,
                branch_name=default_branch_scope_class.name,
            )
            == []
        )
        assert (
            await open_relationship_edge_statuses(
                db=db,
                node_id=dataset.rack_id,
                identifier=RACK_TAGS_IDENTIFIER,
                branch_name=default_branch_scope_class.name,
            )
            == []
        )

    async def test_attribute_that_the_branch_removed_from_an_agnostic_kind_is_deleted_on_the_default_branch_from_a_node_from_before_the_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: MigrationScopeDataset,
        dependency_provider: Provider,
    ) -> None:
        branch = await create_branch(branch_name="zone-code-removed", db=db)
        await load_schema_file(
            db=db,
            branch=branch,
            schema_file=schema_file(
                kind_definition("Zone", attributes=[NAME, {**CODE, "state": "absent"}], branch="agnostic")
            ),
        )

        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        await assert_attribute_path_status(
            db=db,
            node_label=ZONE,
            attr_name="code",
            branch_name=default_branch_scope_class.name,
            expected_status="deleted",
        )

    async def test_attribute_added_on_a_branch_reaches_a_node_that_another_branch_merged_after_the_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: MigrationScopeDataset,
        dependency_provider: Provider,
    ) -> None:
        branch = await create_branch(branch_name="tag-color-added", db=db)
        await load_schema_file(
            db=db,
            branch=branch,
            schema_file=schema_file(
                kind_definition("Tag", attributes=[NAME, {**COLOR, "default_value": "grey"}]),
            ),
        )
        other_branch = await create_branch(branch_name="tag-created", db=db)
        await create_and_save(db=db, branch=other_branch, schema=TAG, name="t2")
        await merge_branch(
            compare_before_merge=True,
            db=db,
            branch=other_branch,
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        assert await read_merge_migration_counts(db=db, branch_name=branch.name) == [
            # The tag that the other branch merged after this branch was created.
            MergeMigrationCount(
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT, "node.attribute.add", "schema/TestingTag/color", 1
            ),
        ]

    async def test_default_branch_attribute_reaches_only_devices_created_on_the_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: MigrationScopeDataset,
        dependency_provider: Provider,
    ) -> None:
        default_branch = default_branch_scope_class
        older_ids = [
            (await create_and_save(db=db, branch=default_branch, schema=DEVICE, name=name)).id
            for name in ("old-1", "old-2")
        ]
        branch = await create_branch(branch_name="devices-without-asset-tags", db=db)
        asset_tag = {"name": "asset_tag", "kind": "Text", "optional": True, "default_value": "unassigned"}
        await load_schema_file(
            db=db,
            branch=default_branch,
            schema_file=schema_file(kind_definition("Device", attributes=[NAME, asset_tag])),
        )
        devices = await NodeManager.get_many(db=db, branch=branch, ids=older_ids)
        for index, node_id in enumerate(older_ids):
            device = devices[node_id]
            device.get_attribute("name").value = f"changed-{index}"
            await device.save(db=db)
        for index in range(5):
            await create_and_save(db=db, branch=branch, schema=DEVICE, name=f"new-{index}")

        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        assert await read_merge_migration_counts(db=db, branch_name=branch.name) == [
            MergeMigrationCount(
                SchemaChangeStepDirection.DEFAULT_ON_BRANCH, "node.attribute.add", "schema/TestingDevice/asset_tag", 5
            )
        ]
        await verify_graph(db=db, kinds=[DEVICE])

    async def test_attribute_kind_change_counts_each_node_even_when_their_values_are_the_same(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: MigrationScopeDataset,
        dependency_provider: Provider,
    ) -> None:
        branch = await create_branch(branch_name="ports-with-shared-code", db=db)
        for name in ("port-1", "port-2"):
            await create_and_save(db=db, branch=branch, schema=PORT, name=name, code="shared")
        await load_schema_file(
            db=db,
            branch=default_branch_scope_class,
            schema_file=schema_file(kind_definition("Port", attributes=[NAME, {**CODE, "kind": "TextArea"}])),
        )

        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        assert await read_merge_migration_counts(db=db, branch_name=branch.name) == [
            MergeMigrationCount(
                SchemaChangeStepDirection.DEFAULT_ON_BRANCH, "attribute.kind.update", "schema/TestingPort/code/kind", 2
            )
        ]
        await verify_graph(db=db, kinds=[PORT])
