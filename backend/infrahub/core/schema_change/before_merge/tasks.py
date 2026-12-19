from __future__ import annotations

from prefect import flow

from infrahub.context import InfrahubContext  # noqa: TC001  Prefect resolves the context type at runtime.
from infrahub.core.registry import registry
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_IMPACT_COUNT_CONCURRENCY
from infrahub.core.schema_change.factory import build_before_merge_calculation_runner, build_stored_branch_reader
from infrahub.core.schema_change.impact.migration_counter import MigrationImpactCounter
from infrahub.dependencies.registry import get_component_registry
from infrahub.tasks.registry import WorkerBranchRegistryReloader
from infrahub.workers.dependencies import get_database


@flow(name="schema-change-before-merge-result-calculate", flow_run_name="Run the pre-merge schema checks")
async def calculate_before_merge_result(branch_name: str, impact_id: str, context: InfrahubContext) -> None:  # noqa: ARG001
    database = await get_database()
    component_registry = get_component_registry()
    async with database.start_session() as db:
        runner = await build_before_merge_calculation_runner(
            db=db,
            source_branch=await build_stored_branch_reader(db=db).get_branch(name=branch_name),
            destination_branch=await registry.get_branch(db=db),
            component_registry=component_registry,
            registry_reloader=WorkerBranchRegistryReloader(db=db),
            migration_counter=MigrationImpactCounter(
                database=database, concurrency=SCHEMA_CHANGE_IMPACT_COUNT_CONCURRENCY
            ),
        )
        await runner.run(branch_name=branch_name, impact_id=impact_id)
