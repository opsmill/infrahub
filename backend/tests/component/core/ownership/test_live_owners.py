from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core import registry
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.ownership.models import NODE_HOLDER, NODE_TARGET_HOLDER, HolderKey, Owner, OwnerOrigin
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.ownership.resolver import MAX_NODES_FOR_LINEAGE_WALK, OwnershipResolver
from infrahub.core.timestamp import Timestamp
from tests.helpers.ownership import add_node, create_groups, set_owners, site_from
from tests.helpers.schema.ownership import OWNERSHIP_SCHEMA

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

LIVE = "live-group"
DELETED = "deleted-group"
DELETED_AFTER_BRANCH = "group-deleted-on-default-branch-after-the-branch"
DELETED_FROM_BRANCH = "group-deleted-from-the-branch"
"""An account group, which is branch-agnostic, so its delete on the branch reaches every branch."""

DELETED_ON_BRANCH = "deleted-on-branch-tenant"
"""A branch-aware node, so its delete on the branch reaches only that branch."""

OWNERS = (LIVE, DELETED, DELETED_AFTER_BRANCH, DELETED_FROM_BRANCH, DELETED_ON_BRANCH)


OWNERS_OF_TENANTS_READ_TOGETHER = {"tenant-1": (LIVE, DELETED), "tenant-2": (DELETED, DELETED_ON_BRANCH)}
"""Owner names by tenant. The tenants share the deleted owner, and each one has a live owner that the other lacks."""


@dataclass
class LiveOwnersDataset:
    """Every holder has the nodes of `OWNERS` as owners."""

    default_branch: Branch
    other_branch: Branch
    """The branch that starts after the delete of `deleted-group` and before every other delete."""

    ids: dict[str, str]
    """The ID of each owner and each node, by name."""

    before_delete: Timestamp
    """A time after the owners were set, and before the first delete."""


@dataclass
class LiveOwnersTestCase:
    name: str
    node: str
    origin: OwnerOrigin
    field: str | None = None


LIVE_OWNERS_TEST_CASES: list[LiveOwnersTestCase] = [
    LiveOwnersTestCase(name="own_owners", node="tenant", origin=OwnerOrigin.SELF),
    LiveOwnersTestCase(name="owners_of_the_parent", node="rack", origin=OwnerOrigin.PARENT),
    LiveOwnersTestCase(name="owners_of_the_profile", node="device-with-profile", origin=OwnerOrigin.PROFILE),
    LiveOwnersTestCase(name="copy_from_the_template", node="site-from-template", origin=OwnerOrigin.TEMPLATE),
    LiveOwnersTestCase(name="own_owners_of_an_attribute", node="tenant", field="name", origin=OwnerOrigin.SELF),
    LiveOwnersTestCase(name="own_owners_of_a_relationship", node="rack", field="tenant", origin=OwnerOrigin.SELF),
    LiveOwnersTestCase(name="field_with_the_owners_of_its_node", node="rack", field="name", origin=OwnerOrigin.OBJECT),
]


class TestLiveOwners:
    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> LiveOwnersDataset:
        branch = default_branch_scope_class
        registry.schema.register_schema(schema=OWNERSHIP_SCHEMA, branch=branch.name)
        branch.update_schema_hash()
        ids = await create_groups(db=db, names=(LIVE, DELETED, DELETED_AFTER_BRANCH, DELETED_FROM_BRANCH))
        ids[DELETED_ON_BRANCH] = (await add_node(db=db, kind="TestTenant", name=DELETED_ON_BRANCH)).id
        owner_ids = tuple(ids[name] for name in OWNERS)

        tenant = await add_node(db=db, kind="TestTenant", name="tenant")
        rack = await add_node(db=db, kind="TestRack", name="rack", tenant=tenant)
        profile = await add_node(db=db, kind="ProfileTestDevice", profile_name="profile", profile_priority=10)
        template = await add_node(db=db, kind="TemplateTestSite", template_name="template")
        for node_id, holder in (
            (tenant.id, NODE_HOLDER),
            (tenant.id, _field_holder(branch=branch, kind="TestTenant", field="name")),
            (rack.id, _field_holder(branch=branch, kind="TestRack", field="tenant")),
            (profile.id, NODE_TARGET_HOLDER),
            (template.id, NODE_TARGET_HOLDER),
        ):
            await set_owners(db=db, branch=branch, node_id=node_id, owner_ids=owner_ids, holder=holder)
        device = await add_node(db=db, kind="TestDevice", name="device", rack=rack, profiles=[profile])
        ids |= {"tenant": tenant.id, "rack": rack.id, "device-with-profile": device.id, "profile": profile.id}
        ids["site-from-template"] = await site_from(db=db, branch=branch, template=template, name="site")
        for name, owner_names in OWNERS_OF_TENANTS_READ_TOGETHER.items():
            ids[name] = (await add_node(db=db, kind="TestTenant", name=name)).id
            await set_owners(db=db, branch=branch, node_id=ids[name], owner_ids=_sorted_ids(ids, *owner_names))

        before_delete = Timestamp()
        await _delete(db=db, branch=branch, node_id=ids[DELETED])
        other_branch = await create_branch(branch_name="branch2", db=db)
        await _delete(db=db, branch=branch, node_id=ids[DELETED_AFTER_BRANCH])
        await _delete(db=db, branch=other_branch, node_id=ids[DELETED_FROM_BRANCH])
        await _delete(db=db, branch=other_branch, node_id=ids[DELETED_ON_BRANCH])
        return LiveOwnersDataset(default_branch=branch, other_branch=other_branch, ids=ids, before_delete=before_delete)

    # With a limit of 0 nodes, the resolver reads one level of parents for each query.
    @pytest.mark.parametrize("walk_limit", [MAX_NODES_FOR_LINEAGE_WALK, 0])
    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in LIVE_OWNERS_TEST_CASES])
    async def test_live_owners_are_the_owners_that_exist_on_the_branch_at_the_read_time(
        self,
        db: InfrahubDatabase,
        dataset: LiveOwnersDataset,
        test_case: LiveOwnersTestCase,
        walk_limit: int,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("infrahub.core.ownership.resolver.MAX_NODES_FOR_LINEAGE_WALK", walk_limit)
        node_id = dataset.ids[test_case.node]
        node = await NodeManager.get_one(db=db, branch=dataset.default_branch, id=node_id, raise_on_error=True)
        holder = (
            _field_holder(branch=dataset.default_branch, kind=node.get_kind(), field=test_case.field)
            if test_case.field
            else NODE_HOLDER
        )
        reads: dict[str, tuple[Branch, Timestamp | None]] = {
            "default branch": (dataset.default_branch, None),
            "other branch": (dataset.other_branch, None),
            "before the delete": (dataset.default_branch, dataset.before_delete),
        }

        live: dict[str, tuple[str, ...]] = {}
        labelled: dict[str, tuple[str, ...]] = {}
        for name, (branch, at) in reads.items():
            repository = OwnershipRepository(db=db, branch=branch, at=at)
            resolved = await OwnershipResolver(repository=repository, liveness=True).resolve_holders(
                holders=[(node_id, holder)]
            )
            ownership = resolved[node_id, holder]
            assert ownership.origin is test_case.origin
            assert ownership.owner_ids == _ids(dataset, *OWNERS)
            live[name] = ownership.live_owner_ids
            labels = await repository.read_labels(node_ids=list(ownership.owner_ids))
            labelled[name] = tuple(owner_id for owner_id in ownership.owner_ids if owner_id in labels)

        assert live == {
            "default branch": _ids(dataset, LIVE, DELETED_ON_BRANCH),
            "other branch": _ids(dataset, LIVE),
            "before the delete": _ids(dataset, *OWNERS),
        }
        assert live == labelled

    async def test_owners_that_a_profile_gives_tell_which_ones_are_live(
        self, db: InfrahubDatabase, dataset: LiveOwnersDataset
    ) -> None:
        holder = (dataset.ids["profile"], NODE_TARGET_HOLDER)
        repository = OwnershipRepository(db=db, branch=dataset.default_branch, at=None)

        resolved = await OwnershipResolver(repository=repository, liveness=True).resolve_holders(holders=[holder])

        assert resolved[holder].owner_ids == _ids(dataset, *OWNERS)
        assert resolved[holder].live_owner_ids == _ids(dataset, LIVE, DELETED_ON_BRANCH)

    @pytest.mark.parametrize("liveness", [True, False])
    async def test_nodes_read_together_each_get_their_own_owners(
        self, db: InfrahubDatabase, dataset: LiveOwnersDataset, liveness: bool
    ) -> None:
        owner_names_by_node = {**OWNERS_OF_TENANTS_READ_TOGETHER, "device-with-profile": ()}
        repository = OwnershipRepository(db=db, branch=dataset.default_branch, at=None)

        stored = await repository.read(
            node_ids=[dataset.ids[node] for node in owner_names_by_node], attributes=True, liveness=liveness
        )

        live_names = (LIVE, DELETED_ON_BRANCH)
        assert {node_id: dict(node.owners) for node_id, node in stored.items()} == {
            dataset.ids[node]: {
                dataset.ids[name]: Owner(id=dataset.ids[name], liveness=name in live_names if liveness else None)
                for name in owner_names
            }
            for node, owner_names in owner_names_by_node.items()
        }

    async def test_live_owners_raise_an_error_when_the_read_did_not_ask_for_them(
        self, db: InfrahubDatabase, dataset: LiveOwnersDataset
    ) -> None:
        node_id = dataset.ids["tenant"]
        repository = OwnershipRepository(db=db, branch=dataset.default_branch, at=None)

        resolved = await OwnershipResolver(repository=repository).resolve(node_ids=[node_id])

        owner_ids = resolved[node_id].owner_ids
        assert owner_ids == _ids(dataset, *OWNERS)
        with pytest.raises(ValueError, match=rf"^The liveness of the owner {owner_ids[0]} was not read$"):
            _ = resolved[node_id].live_owner_ids


def _ids(dataset: LiveOwnersDataset, *names: str) -> tuple[str, ...]:
    return _sorted_ids(dataset.ids, *names)


def _sorted_ids(ids: dict[str, str], *names: str) -> tuple[str, ...]:
    return tuple(sorted(ids[name] for name in names))


def _field_holder(branch: Branch, kind: str, field: str) -> HolderKey:
    holder = HolderKey.for_field(
        schema=registry.schema.get(name=kind, branch=branch, duplicate=False), field_name=field
    )
    assert holder is not None
    return holder


async def _delete(db: InfrahubDatabase, branch: Branch, node_id: str) -> None:
    node = await NodeManager.get_one(db=db, branch=branch, id=node_id, raise_on_error=True)
    await node.delete(db=db)
