"""The nodes of the default branch that each migration of a merge reaches."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT
from infrahub.core.schema_change.enums import SchemaChangeStepDirection
from infrahub.core.schema_change.factory import (
    build_merge_application_repository,
    build_schema_change_history_reader,
)
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.db_validation import open_relationship_edge_statuses
from tests.helpers.schema_load import SCHEMA_FILE_VERSION, store_default_branch_schema
from tests.node_creation import create_and_save

from .helpers import merge_with_the_components_of_a_merge

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

USER_ID = "merge-user"
DEVICE = "TestingDevice"
SCRATCH = "TestingScratch"
SITE = "TestingSite"
RACK = "TestingRack"
TAG = "TestingTag"
RACK_TAGS_IDENTIFIER = "rack__tag"

NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
TAGS: dict[str, Any] = {
    "name": "tags",
    "peer": TAG,
    "cardinality": "many",
    "optional": True,
    "identifier": RACK_TAGS_IDENTIFIER,
}


def _kind(
    name: str,
    *attributes: dict[str, Any],
    branch: str = "aware",
    relationships: tuple[dict[str, Any], ...] = (),
) -> dict[str, Any]:
    return {
        "name": name,
        "namespace": "Testing",
        "include_in_menu": False,
        "branch": branch,
        "attributes": [NAME, *attributes],
        "relationships": list(relationships),
    }


def _schema_file(*nodes: dict[str, Any]) -> dict[str, Any]:
    return {"version": SCHEMA_FILE_VERSION, "nodes": list(nodes)}


@dataclass(frozen=True)
class MigrationScopeDataset:
    """The rack `x1` and the tag `t1`, which the default branch holds before any branch, and no rack has a tag."""

    rack_id: str
    tag_id: str


@dataclass(frozen=True)
class MergeMigrationCount:
    direction: SchemaChangeStepDirection
    migration_name: str
    path: str
    nbr_nodes: int | None


async def _migration_counts_of_the_merge(db: InfrahubDatabase, branch: Branch) -> list[MergeMigrationCount]:
    """Return the number of nodes of each migration of the latest merge of a branch, in the order of its steps."""
    application = await build_merge_application_repository(db=db).get_latest_merge_application(
        source_branch=branch.name
    )
    assert application is not None
    pages = await build_schema_change_history_reader(db=db).list_migrations(
        step_ids=[step.uuid for step in application.steps], limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT, offset=0
    )
    return [
        MergeMigrationCount(
            direction=step.direction,
            migration_name=migration.migration_name,
            path=f"{migration.schema_kind}.{migration.field_name}",
            nbr_nodes=migration.nbr_migrations_executed,
        )
        for step in application.steps
        for migration in pages[step.uuid].migrations
    ]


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
            schema_file=_schema_file(
                _kind("Device"),
                _kind("Scratch", branch="local"),
                _kind("Site", branch="agnostic"),
                _kind("Tag"),
                _kind("Rack", relationships=(TAGS,)),
            ),
        )
        await create_and_save(db=db, branch=default_branch_scope_class, schema=DEVICE, name="d1")
        await create_and_save(db=db, branch=default_branch_scope_class, schema=SCRATCH, name="s1")
        await create_and_save(db=db, branch=default_branch_scope_class, schema=SITE, name="p1")
        rack = await create_and_save(db=db, branch=default_branch_scope_class, schema=RACK, name="x1")
        tag = await create_and_save(db=db, branch=default_branch_scope_class, schema=TAG, name="t1")
        return MigrationScopeDataset(rack_id=rack.id, tag_id=tag.id)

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
            schema_file=_schema_file(
                _kind("Device", {"name": "draft", "branch": "local", **default_value}),
                _kind("Scratch", {"name": "note", **default_value}, branch="local"),
                _kind("Site", {"name": "region", **default_value}, branch="agnostic"),
            ),
        )
        await create_and_save(db=db, branch=branch, schema=SITE, name="p3")
        await create_and_save(db=db, branch=default_branch_scope_class, schema=DEVICE, name="d2")
        await create_and_save(db=db, branch=default_branch_scope_class, schema=SCRATCH, name="s2")
        await create_and_save(db=db, branch=default_branch_scope_class, schema=SITE, name="p2")
        await load_schema_file(
            db=db,
            branch=default_branch_scope_class,
            schema_file=_schema_file(_kind("Site", {"name": "timezone", **default_value}, branch="agnostic")),
        )

        await merge_with_the_components_of_a_merge(
            db=db,
            branch=branch,
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        assert await _migration_counts_of_the_merge(db=db, branch=branch) == [
            # The load on the default branch reached the site that the branch created, which every branch reads.
            MergeMigrationCount(
                SchemaChangeStepDirection.DEFAULT_ON_BRANCH, "node.attribute.add", "TestingSite.timezone", 0
            ),
            # Every device: no merge copies the data that only its branch holds.
            MergeMigrationCount(
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT, "node.attribute.add", "TestingDevice.draft", 2
            ),
            # Every node of a kind whose data only its branch holds.
            MergeMigrationCount(
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT, "node.attribute.add", "TestingScratch.note", 2
            ),
            # The site that the default branch created after the branch was created.
            MergeMigrationCount(
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT, "node.attribute.add", "TestingSite.region", 1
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
            db=db, branch=branch, schema_file=_schema_file(_kind("Rack", relationships=({**TAGS, "state": "absent"},)))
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
