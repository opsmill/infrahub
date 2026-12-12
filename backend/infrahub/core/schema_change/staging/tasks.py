from __future__ import annotations

from prefect import flow
from prefect.runtime import flow_run

from infrahub import lock
from infrahub.context import InfrahubContext  # noqa: TC001  needed for prefect flow
from infrahub.core import registry
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY
from infrahub.core.schema_change.factory import build_staged_impact_calculator
from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner, WorkflowMigrationValidator
from infrahub.core.schema_change.staging.migration_counter import MigrationImpactCounter
from infrahub.tasks.registry import reload_branch_registry
from infrahub.workers.dependencies import get_database
from infrahub.workflows.utils import add_tags


@flow(
    name="schema-change-staged-impact-calculate",
    flow_run_name="Calculate the impact of the schema change staged on branch {branch_name}",
)
async def calculate_staged_impact(branch_name: str, impact_id: str, context: InfrahubContext) -> None:  # noqa: ARG001
    await add_tags(branches=[branch_name])

    database = await get_database()
    lock_registry = lock.registry

    async with database.start_session() as db:
        calculator = build_staged_impact_calculator(
            db=db,
            schema_manager=registry.schema,
            lock_registry=lock_registry,
            registry_reloader=reload_branch_registry,
            default_branch_name=registry.default_branch,
            validation_runner=StepValidationRunner(migration_validator=WorkflowMigrationValidator()),
            migration_counter=MigrationImpactCounter(
                database=database, concurrency=SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY
            ),
        )
        await calculator.calculate(branch_name=branch_name, impact_id=impact_id, task_id=str(flow_run.id))
