from __future__ import annotations

import asyncio

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE
from infrahub.core.schema_change.factory import (
    build_schema_change_impact_builder,
    build_schema_replay_planner,
    build_staged_operation_checker,
)
from infrahub.core.schema_change.impact_repository import build_running_staged_impact
from infrahub.core.schema_change.staging.calculator import StagedImpactCalculator
from infrahub.core.timestamp import Timestamp
from infrahub.lock import InfrahubLockRegistry, get_lock_cache_key
from tests.unit.core.schema_change.staging.helpers import (
    FixedBranchReader,
    FixedBranchSchemaReader,
    PausingStagedSchemaChangeReader,
    RecordingImpactStore,
    RecordingMigrationCounter,
    RecordingStepValidator,
)

BRANCH_NAME = "device-serials"
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
TASK_ID = "0d9f6c1e-3333-4b7a-8e21-6f5a4c3b2a10"
LOCK_TTL_SECONDS = 1


async def test_a_calculation_that_outlasts_the_time_to_live_of_its_lock_holds_the_lock_until_it_ends(
    redis: dict[int, int] | None,
) -> None:
    lock_registry = InfrahubLockRegistry(local_only=False)
    connection = lock_registry.connection
    assert connection is not None
    lock_key = get_lock_cache_key(name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE)
    tokens: list[bytes | str | None] = []

    async def outlast_the_lock() -> None:
        tokens.append(await connection.get(lock_key))
        await asyncio.sleep(LOCK_TTL_SECONDS * 2)
        tokens.append(await connection.get(lock_key))

    impact = build_running_staged_impact(branch=BRANCH_NAME, at=Timestamp(), user_id=USER_ID)
    calculator = StagedImpactCalculator(
        impacts=RecordingImpactStore(impact=impact, journal=[]),
        schema_changes=PausingStagedSchemaChangeReader(pause=outlast_the_lock),
        branch_reader=FixedBranchReader(branches=[], journal=[]),
        schema_reader=FixedBranchSchemaReader(states={}, journal=[]),
        operation_checker=build_staged_operation_checker(),
        planner=build_schema_replay_planner(),
        impact_builder=build_schema_change_impact_builder(
            validation_runner=RecordingStepValidator(), migration_counter=RecordingMigrationCounter()
        ),
        lock_registry=lock_registry,
        lock_ttl_seconds=LOCK_TTL_SECONDS,
        default_branch_name="main",
    )

    await calculator.calculate(branch_name=BRANCH_NAME, impact_id=impact.uuid, task_id=TASK_ID)

    assert len(tokens) == 2
    assert tokens[0] is not None
    assert tokens[1] == tokens[0]
    assert await connection.get(lock_key) is None
