from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING

from infrahub.core.migrations.schema.models import SchemaApplyMigrationData
from infrahub.core.migrations.schema.tasks import schema_apply_migrations
from infrahub.workflows.catalogue import SCHEMA_APPLY_MIGRATION

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.models import SchemaUpdateMigrationInfo
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.timestamp import Timestamp
    from infrahub.services.adapters.workflow import InfrahubWorkflow


class MigrationExecutor(Enum):
    """Determines how migrations are executed."""

    DIRECT = "direct"
    """Run the migration flow in the process that applies the schema update."""

    WORKFLOW = "workflow"
    """Run the migration flow through the workflow service."""


class SchemaUpdateMigrationRunner:
    """Run the migrations of a schema update, in the process or through the workflow service.

    It writes no schema, changes neither the schema of the registry nor the hash of the branch, and never rolls back.
    """

    def __init__(self, executor: MigrationExecutor, workflow: InfrahubWorkflow | None = None) -> None:
        """Build the runner.

        Raises:
            RuntimeError: When the executor is `WORKFLOW` and no workflow service is given.

        """
        if executor is MigrationExecutor.WORKFLOW and workflow is None:
            raise RuntimeError("Workflow service is required but not provided")
        self.executor = executor
        self.workflow = workflow

    @property
    def requires_context(self) -> bool:
        """Whether a run needs the context of the request that started it."""
        return self.executor is MigrationExecutor.WORKFLOW

    async def run(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        candidate_schema: SchemaBranch,
        at: Timestamp,
        migrations: list[SchemaUpdateMigrationInfo],
        context: InfrahubContext | None,
        user_id: str,
        step_id: str | None,
        node_scope: MigrationNodeScope | None,
        operation_ats: Sequence[Timestamp],
    ) -> tuple[list[str], Exception | None]:
        """Run the migrations and return their error messages and the exception that they raised, if any.

        Args:
            branch: Branch that the migrations run on
            origin_schema: Schema that the migrations compare the candidate against
            candidate_schema: Schema that the branch has after the update
            at: Timestamp of every write of the migrations
            migrations: Migrations to run
            context: Context of the request, which the `WORKFLOW` executor needs
            user_id: User ID for every write of the migrations
            step_id: The step that the migrations report to, or None when they report to none
            node_scope: The nodes that the migrations run on, or None to run them on every node
            operation_ats: Timestamps of the earlier writes of the same operation, whose vertices keep their
                previous metadata

        Raises:
            RuntimeError: When the executor is `WORKFLOW` and the context is missing.

        """
        apply_migration_data = SchemaApplyMigrationData(
            branch=branch,
            new_schema=candidate_schema,
            previous_schema=origin_schema,
            migrations=migrations,
            at=at,
            user_id=user_id,
            step_id=step_id,
            node_scope=node_scope,
            operation_ats=list(operation_ats),
        )
        if self.executor is MigrationExecutor.WORKFLOW:
            return await self._run_via_workflow(apply_migration_data=apply_migration_data, context=context)
        return await self._run_directly(apply_migration_data=apply_migration_data)

    async def _run_via_workflow(
        self, apply_migration_data: SchemaApplyMigrationData, context: InfrahubContext | None
    ) -> tuple[list[str], Exception | None]:
        if self.workflow is None:
            raise RuntimeError("Workflow service is required but not provided")
        if context is None:
            raise RuntimeError("Context is required but not provided")

        error_msgs: list[str] = []
        exception: Exception | None = None

        try:
            error_msgs = await self.workflow.execute_workflow(
                workflow=SCHEMA_APPLY_MIGRATION,
                context=context,
                expected_return=list[str],
                parameters={"message": apply_migration_data},
            )
        # Any migration failure must be captured so the caller can roll back before re-raising it
        except Exception as exc:  # noqa: BLE001
            exception = exc

        return error_msgs, exception

    async def _run_directly(self, apply_migration_data: SchemaApplyMigrationData) -> tuple[list[str], Exception | None]:
        error_msgs: list[str] = []
        exception: Exception | None = None

        try:
            error_msgs = await schema_apply_migrations(message=apply_migration_data)
        # Any migration failure must be captured so the caller can roll back before re-raising it
        except Exception as exc:  # noqa: BLE001
            exception = exc

        return error_msgs, exception
