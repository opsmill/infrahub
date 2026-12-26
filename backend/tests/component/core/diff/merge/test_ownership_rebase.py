from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch.data_deleter import BranchDataDeleter
from infrahub.core.changelog.builder import build_diff_changelog_collector
from infrahub.core.constants import DiffAction
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.ownership.queries import NoOwnerVertexCreateQuery
from infrahub.core.schema_change.factory import build_schema_change_repository
from tests.helpers.branch_rebase import rebase_branch_graph
from tests.helpers.ownership import (
    OWNERS_FIELD,
    OwnerDataset,
    read_owners,
    set_owners,
    site_from,
    site_template,
)

from ._ownership import count_active_holder_edges, has_owner_change, holder_edges, merge, owner_property, update_diff

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.diff.repository.repository import DiffRepository
    from infrahub.database import InfrahubDatabase


async def test_owner_change_of_a_branch_stays_in_the_diff_after_a_rebase(
    db: InfrahubDatabase, default_branch: Branch, diff_repository: DiffRepository, dataset: OwnerDataset
) -> None:
    tenant_id = dataset.ids["tenant-a"]
    rack_id = dataset.ids["rack-a"]
    await set_owners(db=db, branch=default_branch, node_id=tenant_id, owner_ids=dataset.owners(("dc-emea",)))
    branch = await create_branch(db=db, branch_name="branch-change")
    await set_owners(db=db, branch=branch, node_id=tenant_id, owner_ids=dataset.owners(("security",)))
    await set_owners(db=db, branch=default_branch, node_id=rack_id, owner_ids=dataset.owners(("network-emea",)))
    assert await read_owners(db=db, branch=branch, node_id=rack_id) is None

    await rebase_branch_graph(db=db, branch=branch)

    assert await read_owners(db=db, branch=branch, node_id=tenant_id) == dataset.owners(("security",))
    assert await read_owners(db=db, branch=branch, node_id=rack_id) == dataset.owners(("network-emea",))
    assert await read_owners(db=db, branch=default_branch, node_id=tenant_id) == dataset.owners(("dc-emea",))
    assert await read_owners(db=db, branch=default_branch, node_id=rack_id) == dataset.owners(("network-emea",))
    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    owners = owner_property(diff=diff, node_id=tenant_id)
    assert (owners.previous_value, owners.new_value, owners.action) == (
        dataset.owner_list(("dc-emea",)),
        dataset.owner_list(("security",)),
        DiffAction.UPDATED,
    )
    assert rack_id not in {node.uuid for node in diff.nodes}
    await merge(db=db, branch=branch)
    assert await read_owners(db=db, branch=default_branch, node_id=tenant_id) == dataset.owners(("security",))
    assert await read_owners(db=db, branch=default_branch, node_id=rack_id) == dataset.owners(("network-emea",))


async def test_rebase_after_both_branches_set_the_same_owners(
    db: InfrahubDatabase, default_branch: Branch, diff_repository: DiffRepository, dataset: OwnerDataset
) -> None:
    tenant_id = dataset.ids["tenant-a"]
    owner_ids = dataset.owners(("network-emea", "security"))
    await set_owners(db=db, branch=default_branch, node_id=tenant_id, owner_ids=dataset.owners(("dc-emea",)))
    branch = await create_branch(db=db, branch_name="same-owners")
    await set_owners(db=db, branch=default_branch, node_id=tenant_id, owner_ids=owner_ids)
    await set_owners(db=db, branch=branch, node_id=tenant_id, owner_ids=owner_ids)
    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    assert diff.get_all_conflicts() == {}

    await rebase_branch_graph(db=db, branch=branch)

    assert await read_owners(db=db, branch=branch, node_id=tenant_id) == owner_ids
    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    assert not has_owner_change(diff=diff)
    await merge(db=db, branch=branch)
    assert await read_owners(db=db, branch=default_branch, node_id=tenant_id) == owner_ids
    assert await count_active_holder_edges(db=db, branch=default_branch, node_id=tenant_id) == len(owner_ids)


async def _rename(db: InfrahubDatabase, branch: Branch, node_id: str, name: str) -> None:
    node = await NodeManager.get_one(db=db, branch=branch, id=node_id, raise_on_error=True)
    node.get_attribute(name="name").value = name
    await node.save(db=db)


async def test_rebase_changelog_leaves_out_owners_that_the_branch_changed_and_set_back(
    db: InfrahubDatabase, default_branch: Branch, diff_repository: DiffRepository, dataset: OwnerDataset
) -> None:
    """The renamed tenant gets its first owners back on the branch, and the rack keeps the new owners of the branch."""
    tenant_id = dataset.ids["tenant-a"]
    rack_id = dataset.ids["rack-a"]
    first_owner_ids = dataset.owners(("dc-emea",))
    for node_id in (tenant_id, rack_id):
        await set_owners(db=db, branch=default_branch, node_id=node_id, owner_ids=first_owner_ids)
    branch = await create_branch(db=db, branch_name="owners-set-back")
    for node_id in (tenant_id, rack_id):
        await set_owners(db=db, branch=branch, node_id=node_id, owner_ids=dataset.owners(("security",)))
    await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    await set_owners(db=db, branch=branch, node_id=tenant_id, owner_ids=first_owner_ids)
    await _rename(db=db, branch=branch, node_id=tenant_id, name="tenant-renamed")
    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    assert owner_property(diff=diff, node_id=tenant_id).action is DiffAction.UNCHANGED
    await rebase_branch_graph(db=db, branch=branch)

    changelogs = await build_diff_changelog_collector(diff=diff, db=db, branch=branch).collect_changelogs()

    assert {
        changelog.node_id: (changelog.attributes[OWNERS_FIELD].value_previous, changelog.attributes[OWNERS_FIELD].value)
        for _, changelog in changelogs
        if OWNERS_FIELD in changelog.attributes
    } == {rack_id: (dataset.owner_list(("dc-emea",)), dataset.owner_list(("security",)))}


async def test_rebase_changelog_leaves_out_a_closed_template_mark_when_the_default_branch_has_other_owners(
    db: InfrahubDatabase, default_branch: Branch, diff_repository: DiffRepository, dataset: OwnerDataset
) -> None:
    """The branch closes the mark of two sites, and the default branch gives other owners to the first one."""
    template = await site_template(db=db, default_branch=default_branch, dataset=dataset)
    changed_site_id = await site_from(db=db, branch=default_branch, template=template, name="site-changed")
    other_site_id = await site_from(db=db, branch=default_branch, template=template, name="site-other")
    branch = await create_branch(db=db, branch_name="mark-closed")
    for site_id in (changed_site_id, other_site_id):
        await set_owners(db=db, branch=branch, node_id=site_id, owner_ids=dataset.owners(("dc-emea",)))
    await set_owners(db=db, branch=default_branch, node_id=changed_site_id, owner_ids=dataset.owners(("security",)))
    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    await rebase_branch_graph(db=db, branch=branch)

    changelogs = await build_diff_changelog_collector(diff=diff, db=db, branch=branch).collect_changelogs()

    assert await read_owners(db=db, branch=branch, node_id=changed_site_id) == dataset.owners(("security",))
    assert {
        changelog.node_id: (changelog.attributes[OWNERS_FIELD].value_previous, changelog.attributes[OWNERS_FIELD].value)
        for _, changelog in changelogs
        if OWNERS_FIELD in changelog.attributes
    } == {other_site_id: (dataset.owner_list(("dc-emea",)), dataset.owner_list(("dc-emea",)))}


async def test_rebase_changelog_leaves_out_the_owners_of_a_template_that_the_branch_deleted(
    db: InfrahubDatabase, default_branch: Branch, diff_repository: DiffRepository, dataset: OwnerDataset
) -> None:
    """The branch deletes the template of one site, and sets the owners that another template copied to its site."""
    deleted_template = await site_template(db=db, default_branch=default_branch, dataset=dataset)
    kept_template = await site_template(db=db, default_branch=default_branch, dataset=dataset, name="apac-site")
    site_id = await site_from(db=db, branch=default_branch, template=deleted_template, name="site-deleted")
    kept_site_id = await site_from(db=db, branch=default_branch, template=kept_template, name="site-kept")
    branch = await create_branch(db=db, branch_name="template-deleted")
    template = await NodeManager.get_one(db=db, branch=branch, id=deleted_template.id, raise_on_error=True)
    await template.delete(db=db)
    await set_owners(db=db, branch=branch, node_id=kept_site_id, owner_ids=dataset.owners(("dc-emea",)))
    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    await rebase_branch_graph(db=db, branch=branch)

    changelogs = await build_diff_changelog_collector(diff=diff, db=db, branch=branch).collect_changelogs()

    assert {
        changelog.node_id: (set(changelog.attributes), set(changelog.relationships))
        for _, changelog in changelogs
        if changelog.node_kind == "TestSite"
    } == {site_id: (set(), {"object_template"}), kept_site_id: ({OWNERS_FIELD}, set())}


async def test_rebase_keeps_the_new_global_owners_of_a_branch_agnostic_node(
    db: InfrahubDatabase, default_branch: Branch, dataset: OwnerDataset
) -> None:
    group_id = dataset.ids["security"]
    await set_owners(db=db, branch=default_branch, node_id=group_id, owner_ids=dataset.owners(("dc-emea",)))
    branch = await create_branch(db=db, branch_name="global-owner-rebase")
    await set_owners(db=db, branch=default_branch, node_id=group_id, owner_ids=dataset.owners(("network-emea",)))
    await set_owners(db=db, branch=branch, node_id=dataset.ids["tenant-a"], owner_ids=dataset.owners(("dc-emea",)))
    edges = await holder_edges(db=db, node_id=group_id)

    await rebase_branch_graph(db=db, branch=branch)

    assert await holder_edges(db=db, node_id=group_id) == edges
    assert await read_owners(db=db, branch=branch, node_id=group_id) == dataset.owners(("network-emea",))
    assert await read_owners(db=db, branch=branch, node_id=dataset.ids["tenant-a"]) == dataset.owners(("dc-emea",))


async def _count_no_owner_vertices(db: InfrahubDatabase) -> int:
    results = await db.execute_query(query="MATCH (n:NoOwner) RETURN count(n) AS total")
    return results[0]["total"]


async def test_rebase_keeps_the_no_owner_vertex_when_the_branch_closed_its_only_edge(
    db: InfrahubDatabase, default_branch: Branch, dataset: OwnerDataset
) -> None:
    tenant_id = dataset.ids["tenant-a"]
    await NoOwnerVertexCreateQuery().execute(db=db)
    branch = await create_branch(db=db, branch_name="no-owner-closed")
    await set_owners(db=db, branch=branch, node_id=tenant_id, owner_ids=())
    await set_owners(db=db, branch=branch, node_id=tenant_id, owner_ids=dataset.owners(("security",)))

    await rebase_branch_graph(db=db, branch=branch)

    assert await _count_no_owner_vertices(db=db) == 1


async def test_branch_delete_keeps_the_no_owner_vertex_when_the_branch_held_its_only_edge(
    db: InfrahubDatabase, default_branch: Branch, dataset: OwnerDataset
) -> None:
    await NoOwnerVertexCreateQuery().execute(db=db)
    branch = await create_branch(db=db, branch_name="no-owner-deleted")
    await set_owners(db=db, branch=branch, node_id=dataset.ids["tenant-a"], owner_ids=())

    await BranchDataDeleter(db=db, batch_size=5, schema_change_records=build_schema_change_repository(db=db)).delete(
        branch=branch
    )

    assert await _count_no_owner_vertices(db=db) == 1
