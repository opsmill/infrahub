"""The nodes of the default branch that each migration of a merge reaches."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.schema_change.enums import SchemaChangeStepDirection
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.db_validation import assert_attribute_path_status, open_relationship_edge_statuses
from tests.helpers.schema_load import kind_definition, schema_file, store_default_branch_schema
from tests.node_creation import create_and_save

from .helpers import (
    MergeMigrationCount,
    merge_branch_without_schema_changes,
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


class TestNodesThatTheMigrationsOfAMergeReach:
    """Each scenario creates a branch of its own from the default branch, and changes only kinds that no other scenario changes."""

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
            db=db,
            branch=branch,
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        assert await read_merge_migration_counts(db=db, branch_name=branch.name) == [
            # The load on the default branch had already reached the site that the branch created, which every branch reads.
            MergeMigrationCount(
                SchemaChangeStepDirection.DEFAULT_ON_BRANCH, "node.attribute.add", "schema/TestingSite/timezone", 0
            ),
            # Every device: no merge copies the data that only its branch holds.
            MergeMigrationCount(
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT, "node.attribute.add", "schema/TestingDevice/draft", 2
            ),
            # Every node of a kind whose data only its branch holds.
            MergeMigrationCount(
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT, "node.attribute.add", "schema/TestingScratch/note", 2
            ),
            # The site that the default branch created after the branch was created.
            MergeMigrationCount(
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT, "node.attribute.add", "schema/TestingSite/region", 1
            ),
        ]

    async def test_relationship_that_the_branch_removed_is_closed_on_a_node_that_the_default_branch_related_after_the_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: MigrationScopeDataset,
        dependency_provider: Provider,
    ) -> None:
        branch = await create_branch(branch_name="rack-tags-removed", db=db)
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
            db=db,
            branch=branch,
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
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
        await merge_branch_without_schema_changes(
            db=db,
            branch=other_branch,
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        await merge_with_the_components_of_a_merge(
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
