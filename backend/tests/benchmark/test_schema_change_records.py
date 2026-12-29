"""Benchmarks of the reads and the writes of the schema change records that the rebases of branches leave."""

import itertools
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Any

import pytest
from pytest_codspeed import BenchmarkFixture

from infrahub import config
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE
from infrahub.core.schema_change.enums import SchemaChangeStatus, SchemaChangeStepDirection
from infrahub.core.schema_change.factory import build_rebase_application_repository, build_schema_change_repository
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import NBR_WARMUP, reset_database
from tests.component.core.schema_change.helpers import (
    build_direct_planned_step,
    build_planned_step_of_built_change,
    store_applied_rebase,
)
from tests.helpers.schema_change import (
    STAGING_ACCOUNT_ID,
    BranchHistorySeed,
    MigrationSeed,
    SeededSchemaChange,
    attribute_migration,
    build_seeded_operations,
    read_schema_change_records,
    seed_schema_change_history,
    stated_cause,
)

DEFAULT_BRANCH_CHANGES = 10
BRANCH_CHANGES = 3
BUILT_CHANGE_OPERATIONS = 3
REBASED_BRANCHES = 30
WRITE_ROUNDS = 5

HISTORY_QUERY = """
query {
  InfrahubSchemaChange(limit: 10) {
    count
    edges {
      node {
        id
        steps { count edges { node { id status application { id type } schema_change { id branch } } } }
        operations { edges { node { position migrations { count edges { node { migration_name status } } } } } }
      }
    }
  }
}
"""


@dataclass(frozen=True)
class RebasedHistory:
    """The records of a default branch whose schema changes each rebased branch received as steps."""

    default_branch: Branch
    default_branch_changes: list[SeededSchemaChange]
    records: frozenset[str]
    """The UUID of every record."""


async def rebase_new_branch(
    db: InfrahubDatabase, default_branch: Branch, default_branch_changes: list[SeededSchemaChange], branch_name: str
) -> None:
    """Store the schema changes of a branch, then its rebase, which also owns a schema change built for each branch."""
    history = await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(
                branch=branch_name,
                changes=[SchemaChangeStatus.APPLIED] * BRANCH_CHANGES,
                migrations=[MigrationSeed(migration=attribute_migration(causes=[stated_cause(position=0)]))],
                first_version=DEFAULT_BRANCH_CHANGES + 1,
                first_parent_id=default_branch_changes[-1].id,
            )
        ],
    )
    rebase_at = Timestamp()
    await store_applied_rebase(
        db=db,
        default_branch=default_branch.name,
        branch=branch_name,
        branched_from=rebase_at.subtract(hours=1),
        at=rebase_at,
        steps=[
            step
            for changes, direction in (
                (default_branch_changes, SchemaChangeStepDirection.DEFAULT_ON_BRANCH),
                (history.schema_changes, SchemaChangeStepDirection.BRANCH_ON_DEFAULT),
            )
            for step in (
                build_planned_step_of_built_change(
                    direction=direction, operations=build_seeded_operations(nbr_operations=BUILT_CHANGE_OPERATIONS)
                ),
                *(
                    replace(
                        build_direct_planned_step(schema_change_id=change.id, operations=change.operations),
                        direction=direction,
                    )
                    for change in changes
                ),
            )
        ],
    )


@pytest.fixture(scope="module")
async def rebased_history(db: InfrahubDatabase) -> RebasedHistory:
    """Schema changes of the default branch, and `REBASED_BRANCHES` branches rebased on them."""
    default_branch = await reset_database(db=db)
    registry.schema.get_schema_branch(name=default_branch.name).process()
    history = await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(
                branch=default_branch.name,
                changes=[SchemaChangeStatus.APPLIED] * DEFAULT_BRANCH_CHANGES,
                migrations=[MigrationSeed(migration=attribute_migration(causes=[stated_cause(position=0)]))],
            )
        ],
    )
    for index in range(REBASED_BRANCHES):
        await rebase_new_branch(
            db=db,
            default_branch=default_branch,
            default_branch_changes=history.schema_changes,
            branch_name=f"rebased-{index}",
        )
    return RebasedHistory(
        default_branch=default_branch,
        default_branch_changes=history.schema_changes,
        records=frozenset(await read_schema_change_records(db=db)),
    )


@pytest.fixture(scope="module")
def branch_numbers() -> itertools.count[int]:
    """Number each branch whose records are written, so that each one has a name of its own."""
    return itertools.count()


@pytest.fixture
def benchmark_branch(rebased_history: RebasedHistory) -> Branch:
    return rebased_history.default_branch


@pytest.fixture
def benchmark_account_session() -> AccountSession:
    return AccountSession(authenticated=True, auth_type=AuthType.API, account_id=STAGING_ACCOUNT_ID)


def test_read_of_the_schema_changes_of_the_default_branch(run_graphql: Callable[..., Any]) -> None:
    """Read the history of the default branch, without the steps and the migrations of the rebases of other branches."""

    def check(data: dict[str, Any]) -> None:
        assert data["InfrahubSchemaChange"]["count"] == DEFAULT_BRANCH_CHANGES
        for edge in data["InfrahubSchemaChange"]["edges"]:
            steps = edge["node"]["steps"]
            assert steps["count"] == 1
            assert [
                (step["node"]["application"]["type"], step["node"]["schema_change"]["id"]) for step in steps["edges"]
            ] == [("LOAD", edge["node"]["id"])]
            [operation] = edge["node"]["operations"]["edges"]
            assert operation["node"]["migrations"]["count"] == 1

    run_graphql(source=HISTORY_QUERY, check=check)


async def delete_records_of_the_branch(db: InfrahubDatabase, branch_name: str) -> None:
    """Delete every record of a branch, as its deletion does."""
    deleted = await build_schema_change_repository(db=db).delete_branch_schema_changes(
        branch=branch_name, batch_size=config.SETTINGS.database.query_size_limit
    )
    assert deleted == BRANCH_CHANGES


async def delete_rebase_of_the_branch(db: InfrahubDatabase, branch_name: str) -> None:
    """Delete the application of the earlier rebase of a branch, as the start of a rebase does."""
    deleted = await build_rebase_application_repository(db=db).delete_merge_applications(
        branch=branch_name, batch_size=SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE
    )
    assert deleted == 1


@pytest.mark.parametrize(
    "delete",
    [
        pytest.param(delete_records_of_the_branch, id="branch"),
        pytest.param(delete_rebase_of_the_branch, id="earlier-rebase"),
    ],
)
def test_deletion_of_the_records_of_a_rebased_branch(
    exec_async: Callable[..., Any],
    benchmark: BenchmarkFixture,
    db: InfrahubDatabase,
    rebased_history: RebasedHistory,
    branch_numbers: itertools.count[int],
    delete: Callable[[InfrahubDatabase, str], Awaitable[None]],
) -> None:
    """Delete records of a branch among those of the other rebased branches, which are all kept."""

    def rebase_branch() -> tuple[tuple[InfrahubDatabase, str], dict[str, Any]]:
        branch_name = f"deleted-{next(branch_numbers)}"
        exec_async(
            rebase_new_branch,
            db=db,
            default_branch=rebased_history.default_branch,
            default_branch_changes=rebased_history.default_branch_changes,
            branch_name=branch_name,
        )
        return (db, branch_name), {}

    def run(db: InfrahubDatabase, branch_name: str) -> None:
        exec_async(delete, db, branch_name)

    benchmark.pedantic(run, setup=rebase_branch, rounds=WRITE_ROUNDS, warmup_rounds=NBR_WARMUP)

    assert rebased_history.records <= exec_async(read_schema_change_records, db=db).keys()


def test_change_of_the_owner_of_the_schema_change_built_for_a_branch(
    exec_async: Callable[..., Any],
    benchmark: BenchmarkFixture,
    db: InfrahubDatabase,
    rebased_history: RebasedHistory,
    branch_numbers: itertools.count[int],
) -> None:
    """Give a branch the schema change that its rebase built for it, as the end of a rebase after an upgrade does."""
    schema_changes = build_schema_change_repository(db=db)
    rebases = build_rebase_application_repository(db=db)

    def rebase_branch() -> tuple[tuple[str, str, str], dict[str, Any]]:
        branch_name = f"upgraded-{next(branch_numbers)}"
        exec_async(
            rebase_new_branch,
            db=db,
            default_branch=rebased_history.default_branch,
            default_branch_changes=rebased_history.default_branch_changes,
            branch_name=branch_name,
        )
        rebase = exec_async(rebases.get_latest_merge_application, branch=branch_name)
        built_change_id = next(
            step.source_schema_change_id
            for step in rebase.steps
            if step.direction is SchemaChangeStepDirection.BRANCH_ON_DEFAULT
        )
        return (rebase.application.uuid, built_change_id, branch_name), {}

    def run(application_id: str, built_change_id: str, branch_name: str) -> None:
        exec_async(
            rebases.give_built_schema_changes_to_branch,
            application_id=application_id,
            schema_change_ids=[built_change_id],
            branch=branch_name,
        )

    benchmark.pedantic(run, setup=rebase_branch, rounds=WRITE_ROUNDS, warmup_rounds=NBR_WARMUP)

    last_branch_name = f"upgraded-{next(branch_numbers) - 1}"
    deleted = exec_async(
        schema_changes.delete_branch_schema_changes,
        branch=last_branch_name,
        batch_size=config.SETTINGS.database.query_size_limit,
    )
    assert deleted == BRANCH_CHANGES + 1
