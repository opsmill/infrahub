import asyncio

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import NULL_VALUE
from infrahub.core.initialization import create_branch
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.tasks.registry import refresh_branches
from tests.helpers.bulk_branches import create_branches_in_bulk
from tests.helpers.log import find_logged_events
from tests.helpers.paused_branch_list import PausedBranchList


async def test_refresh_branches_keeps_branches_past_the_default_page_size(
    db: InfrahubDatabase,
    default_branch: Branch,
) -> None:
    branch_names = {f"paged-branch-{index}" for index in range(1001)}
    # Cached without a schema copy, so the refresh only updates them and does not load a schema per branch
    for branch in await create_branches_in_bulk(db=db, names=branch_names):
        registry.branch[branch.name] = branch

    await refresh_branches(db=db)

    assert branch_names <= set(registry.branch)
    assert await registry.purge_inactive_branches(db=db) == set()


async def test_refresh_branches_continues_past_a_branch_it_cannot_refresh(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The sweep is the only thing that repairs a stale cache entry, so one bad branch must not end it."""
    broken_branch = await create_branch(db=db, branch_name="broken-branch")
    stale_branch = await create_branch(db=db, branch_name="stale-branch")

    # A branch row whose schema hash never reached storage — how the global branch and a graph
    # predating the field look. Reading it back raises from Branch.active_schema_hash
    await db.execute_query(
        query="MATCH (n:Branch {name: $branch_name}) SET n.schema_hash = $null_value",
        params={"branch_name": broken_branch.name, "null_value": NULL_VALUE},
    )
    assert (await Branch.get_by_name(db=db, name=broken_branch.name)).schema_hash is None

    # Something for the sweep to pick up: a rebase timestamp that only exists in the database
    rebased_branch = await Branch.get_by_name(db=db, name=stale_branch.name)
    rebased_branch.branched_from = Timestamp().to_string()
    await rebased_branch.save(db=db)
    assert registry.branch[stale_branch.name].branched_from != rebased_branch.branched_from

    with caplog.at_level("ERROR", logger="infrahub"):
        await refresh_branches(db=db)

    # The branch it gave up on has to be reported, with its traceback: absorbed is not silent
    failures = find_logged_events(caplog, event=f"Failed to refresh branch '{broken_branch.name}' in the registry")
    assert len(failures) == 1
    assert failures[0]["level"] == "error"
    assert failures[0]["exc_info"]

    assert registry.branch[stale_branch.name].branched_from == rebased_branch.branched_from


async def test_refresh_branches_syncs_a_field_that_only_changed_in_the_database(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
) -> None:
    """A change that leaves the schema hash, branched_from and status alone must still reach the cache."""
    branch = await create_branch(db=db, branch_name="described-branch")

    # Stands in for a BranchUpdate that ran on another worker
    updated_branch = await Branch.get_by_name(db=db, name=branch.name)
    updated_branch.description = "written on another worker"
    await updated_branch.save(db=db)
    assert registry.branch[branch.name].description != updated_branch.description

    await refresh_branches(db=db)

    assert registry.branch[branch.name].description == updated_branch.description


async def test_refresh_branches_leaves_an_unchanged_branch_alone(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
) -> None:
    """A freshly loaded copy of an unchanged branch must compare equal to the cached one, or every sweep replaces it."""
    branch = await create_branch(db=db, branch_name="quiet-branch")
    cached = registry.branch[branch.name]

    await refresh_branches(db=db)
    await refresh_branches(db=db)

    assert registry.branch[branch.name] is cached


async def test_refresh_branches_keeps_a_branch_cached_after_it_read_the_database(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    paused_branch_list: PausedBranchList,
) -> None:
    """A writer caches a branch only after saving it, so a refresh that read the branch earlier must keep that copy."""
    branch = await create_branch(db=db, branch_name="saved-during-refresh")

    async with db.start_session() as refresh_db:
        refresh = asyncio.create_task(refresh_branches(db=refresh_db))
        try:
            await asyncio.wait_for(paused_branch_list.read.wait(), timeout=30)
            saved_branch = await Branch.get_by_name(db=db, name=branch.name)
            saved_branch.description = "saved after the refresh read the database"
            await saved_branch.save(db=db)
            registry.branch[branch.name] = saved_branch
        finally:
            paused_branch_list.resume.set()
            await asyncio.wait_for(refresh, timeout=30)

    assert registry.branch[branch.name] is saved_branch
