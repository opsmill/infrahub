from dataclasses import dataclass

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.ownership.models import (
    NODE_TARGET_HOLDER,
    NODE_TARGET_SOURCES_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
    StoredOwnerState,
)
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.ownership.writer import OwnershipWriter
from infrahub.core.query import QueryType
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.database.validation import verify_graph
from tests.helpers.ownership import USER_ID, add_node
from tests.helpers.schema.ownership import OWNERSHIP_SCHEMA

DEVICE_PROFILE = "ProfileTestDevice"
SITE_TEMPLATE = "TemplateTestSite"
NAME_SOURCES = HolderKey(vertex=HolderVertex.TARGET_SET, holds=HolderList.SOURCES, attribute="name")


@dataclass
class TargetSourcesDataset:
    branch: Branch
    sources: list[str]
    """The IDs of three account groups and one repository, sorted."""

    rack_sources: HolderKey
    """The holder of the sources that a device profile gives to the `rack` of the devices."""


async def _write(
    db: InfrahubDatabase, branch: Branch, node_id: str, holder: HolderKey, owner_ids: tuple[str, ...] | None
) -> Node:
    """Store a state, and return the node with the changelog of the write."""
    node = await NodeManager.get_one(db=db, branch=branch, id=node_id, raise_on_error=True)
    await node.save(db=db)
    await OwnershipWriter(repository=OwnershipRepository(db=db, branch=branch, at=None)).apply(
        node=node, holder=holder, state=StoredOwnerState(owner_ids=owner_ids), at=Timestamp(), user_id=USER_ID
    )
    return node


async def _stored(db: InfrahubDatabase, branch: Branch, node_id: str) -> dict[HolderKey, StoredOwnerState]:
    return dict((await OwnershipRepository(db=db, branch=branch, at=None).read(node_ids=[node_id]))[node_id].holders)


async def _count_target_sets(db: InfrahubDatabase, node_id: str) -> int:
    rows = await db.execute_query(
        query="MATCH (:Node {uuid: $node_id})-[:HAS_TARGET_LINEAGE_SET]->(s:LineageSet) RETURN count(DISTINCT s) AS sets",
        params={"node_id": node_id},
        name="test_count_target_sets",
        type=QueryType.READ,
    )
    return rows[0]["sets"]


class TestTargetSources:
    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> TargetSourcesDataset:
        branch = default_branch_scope_class
        registry.schema.register_schema(schema=OWNERSHIP_SCHEMA, branch=branch.name)
        branch.update_schema_hash()
        groups = [
            (await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name=name)).id
            for name in ("dc-emea", "network-emea", "security")
        ]
        repository = await add_node(
            db=db, kind=InfrahubKind.REPOSITORY, name="cmdb-sync", location="git@github.com:opsmill/cmdb-sync.git"
        )
        rack_sources = HolderKey.for_field(
            schema=registry.schema.get(name="TestDevice", branch=branch, duplicate=False), field_name="rack", given=True
        )
        assert rack_sources is not None
        return TargetSourcesDataset(
            branch=branch, sources=sorted([*groups, repository.id]), rack_sources=rack_sources.sources()
        )

    async def test_profile_stores_the_sources_that_it_gives_next_to_the_owners_that_it_gives(
        self, db: InfrahubDatabase, dataset: TargetSourcesDataset
    ) -> None:
        profile = await add_node(db=db, kind=DEVICE_PROFILE, profile_name="profile-stored", profile_priority=100)
        first, second, third, fourth = dataset.sources

        await _write(db=db, branch=dataset.branch, node_id=profile.id, holder=NODE_TARGET_HOLDER, owner_ids=(first,))
        for holder, source_ids in (
            (NODE_TARGET_SOURCES_HOLDER, (second, fourth)),
            (NAME_SOURCES, (third,)),
            (dataset.rack_sources, (fourth, first)),
        ):
            await _write(db=db, branch=dataset.branch, node_id=profile.id, holder=holder, owner_ids=source_ids)

        assert await _stored(db=db, branch=dataset.branch, node_id=profile.id) == {
            NODE_TARGET_HOLDER: StoredOwnerState(owner_ids=(first,)),
            NODE_TARGET_SOURCES_HOLDER: StoredOwnerState(owner_ids=(second, fourth)),
            NAME_SOURCES: StoredOwnerState(owner_ids=(third,)),
            dataset.rack_sources: StoredOwnerState(owner_ids=(first, fourth)),
        }
        # The owners and the sources that a profile gives to the nodes share one set.
        assert await _count_target_sets(db=db, node_id=profile.id) == 3
        await verify_graph(db=db)

    async def test_object_template_stores_the_sources_that_it_gives(
        self, db: InfrahubDatabase, dataset: TargetSourcesDataset
    ) -> None:
        template = await add_node(db=db, kind=SITE_TEMPLATE, template_name="template-stored")

        await _write(
            db=db,
            branch=dataset.branch,
            node_id=template.id,
            holder=NODE_TARGET_SOURCES_HOLDER,
            owner_ids=tuple(dataset.sources[:2]),
        )

        assert await _stored(db=db, branch=dataset.branch, node_id=template.id) == {
            NODE_TARGET_SOURCES_HOLDER: StoredOwnerState(owner_ids=tuple(dataset.sources[:2]))
        }
        await verify_graph(db=db)

    @pytest.mark.parametrize("cleared", [pytest.param(None, id="null"), pytest.param((), id="empty_list")])
    async def test_clear_of_the_sources_that_a_profile_gives_keeps_the_owners_that_it_gives(
        self, db: InfrahubDatabase, dataset: TargetSourcesDataset, cleared: tuple[str, ...] | None
    ) -> None:
        profile = await add_node(
            db=db, kind=DEVICE_PROFILE, profile_name=f"profile-cleared-{cleared is None}", profile_priority=100
        )
        owners = StoredOwnerState(owner_ids=())
        await _write(db=db, branch=dataset.branch, node_id=profile.id, holder=NODE_TARGET_HOLDER, owner_ids=())
        await _write(
            db=db,
            branch=dataset.branch,
            node_id=profile.id,
            holder=NODE_TARGET_SOURCES_HOLDER,
            owner_ids=tuple(dataset.sources[:2]),
        )

        await _write(
            db=db, branch=dataset.branch, node_id=profile.id, holder=NODE_TARGET_SOURCES_HOLDER, owner_ids=cleared
        )

        assert await _stored(db=db, branch=dataset.branch, node_id=profile.id) == {NODE_TARGET_HOLDER: owners}
        assert await _count_target_sets(db=db, node_id=profile.id) == 1
        await verify_graph(db=db)

    async def test_changelog_records_the_sources_that_a_profile_gives_under_reserved_names(
        self, db: InfrahubDatabase, dataset: TargetSourcesDataset
    ) -> None:
        profile = await add_node(db=db, kind=DEVICE_PROFILE, profile_name="profile-changelog", profile_priority=100)
        first, second = dataset.sources[:2]

        changes = {}
        for holder, name in (
            (NODE_TARGET_SOURCES_HOLDER, "node_metadata__target_sources"),
            (NAME_SOURCES, "name__target_sources"),
            (dataset.rack_sources, "rack__target_sources"),
        ):
            changed = await _write(
                db=db, branch=dataset.branch, node_id=profile.id, holder=holder, owner_ids=(second, first)
            )
            change = changed.node_changelog.attributes[name]
            changes[name] = (change.kind, change.value_previous, change.value)

        assert changes == dict.fromkeys(
            ("node_metadata__target_sources", "name__target_sources", "rack__target_sources"),
            ("List", None, f'["{first}","{second}"]'),
        )

    async def test_sources_that_a_profile_gives_on_a_branch_apply_to_that_branch_only(
        self, db: InfrahubDatabase, dataset: TargetSourcesDataset
    ) -> None:
        profile = await add_node(db=db, kind=DEVICE_PROFILE, profile_name="profile-branch", profile_priority=100)
        await _write(
            db=db, branch=dataset.branch, node_id=profile.id, holder=NAME_SOURCES, owner_ids=(dataset.sources[0],)
        )
        branch = await create_branch(branch_name="target-sources", db=db)

        await _write(db=db, branch=branch, node_id=profile.id, holder=NAME_SOURCES, owner_ids=(dataset.sources[1],))

        assert await _stored(db=db, branch=branch, node_id=profile.id) == {
            NAME_SOURCES: StoredOwnerState(owner_ids=(dataset.sources[1],))
        }
        assert await _stored(db=db, branch=dataset.branch, node_id=profile.id) == {
            NAME_SOURCES: StoredOwnerState(owner_ids=(dataset.sources[0],))
        }
        assert await _count_target_sets(db=db, node_id=profile.id) == 1
        await verify_graph(db=db)
