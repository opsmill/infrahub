from __future__ import annotations

from prefect import flow
from prefect.runtime import flow_run

from infrahub import lock
from infrahub.branch.status_checker import build_branch_status_checker
from infrahub.context import InfrahubContext  # noqa: TC001  needed for prefect flow
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.update_coordinator import SchemaUpdateCoordinator, WorkflowMigrations
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY
from infrahub.core.schema_change.factory import (
    build_schema_change_repository,
    build_staged_impact_calculator,
    build_staged_schema_change_applier,
)
from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner, WorkflowMigrationValidator
from infrahub.core.schema_change.staging.applier import UnappliedStagedChange
from infrahub.core.schema_change.staging.migration_counter import MigrationImpactCounter
from infrahub.exceptions import StagedSchemaChangeNotAppliedError
from infrahub.schema.load_applier import SchemaChangeAppliedNotifier, SchemaUpdateNotifier
from infrahub.tasks.registry import reload_branch_registry
from infrahub.workers.dependencies import get_cache, get_component, get_database, get_event_service, get_workflow


@flow(
    name="schema-change-staged-impact-calculate",
    flow_run_name="Calculate the impact of the staged schema change",
)
async def calculate_staged_impact(branch_name: str, impact_id: str, context: InfrahubContext) -> None:  # noqa: ARG001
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


@flow(
    name="schema-change-staged-apply",
    flow_run_name="Apply the staged schema change",
)
async def apply_staged_schema_change(branch_name: str, schema_change_id: str, context: InfrahubContext) -> None:
    """Apply the schema change staged on a branch, when it is still the one that the request named.

    Raises:
        StagedSchemaChangeNotAppliedError: When the apply is refused, when the calculation of its impact failed, or
            when its application ended before the update started; the schema and the data of the branch are not
            changed.
        SchemaUpdateRollbackError: When the update failed and its rollback did not complete; the branch is left in
            the status apply failed, with its writes blocked, until a recovery.
        BranchNotFoundError: When the database does not hold the branch.
        Exception: What the calculation of the impact or the update raised, once the apply is recorded as failed.

    """
    database = await get_database()
    lock_registry = lock.registry
    workflow = get_workflow()
    cache = await get_cache()
    component = await get_component()
    event_service = await get_event_service()

    async with database.start_session() as db:
        applier = build_staged_schema_change_applier(
            db=db,
            schema_manager=registry.schema,
            lock_registry=lock_registry,
            registry_reloader=reload_branch_registry,
            default_branch_name=registry.default_branch,
            validation_runner=StepValidationRunner(migration_validator=WorkflowMigrationValidator()),
            migration_counter=MigrationImpactCounter(
                database=database, concurrency=SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY
            ),
            status_checker=build_branch_status_checker(db=db, cache=cache),
            update_executor=SchemaUpdateCoordinator(
                db=db,
                schema_manager=registry.schema,
                rollbacker=GraphRollbacker(db=db),
                migration_runner=SchemaUpdateMigrationRunner(
                    executor=MigrationExecutor.WORKFLOW,
                    record_store=build_schema_change_repository(db=db),
                    workflow=workflow,
                ),
            ),
            announcer=SchemaChangeAppliedNotifier(
                schema_update_notifier=SchemaUpdateNotifier(
                    branch_registry=registry, schema_hash_refresher=component, event_service=event_service
                ),
                event_service=event_service,
            ),
            cache=cache,
            worker_liveness=component,
        )
        result = await applier.apply(
            branch_name=branch_name,
            schema_change_id=schema_change_id,
            user_id=context.account.account_id or SYSTEM_USER_ID,
            migrations_run=WorkflowMigrations(context=context),
            task_id=str(flow_run.id),
        )
    if isinstance(result, UnappliedStagedChange):
        raise StagedSchemaChangeNotAppliedError(input_value=result.error)
