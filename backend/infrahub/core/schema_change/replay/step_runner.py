from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaChangeStepStatus
from infrahub.exceptions import MigrationError, SchemaChangeStepNotFoundError, ValidationError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.models import SchemaDiff, SchemaUpdateMigrationInfo
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.migration_runner import SchemaUpdateMigrationRunner
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate, SchemaCandidateBuilder
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.timestamp import Timestamp


class StepSchemaUpdateExecutor(Protocol):
    """Saves a schema on a branch and runs its migrations, with every write stamped at one timestamp."""

    async def execute(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        rollback_schema: SchemaBranch,
        candidate_schema: SchemaBranch,
        at: Timestamp,
        context: InfrahubContext,
        diff: SchemaDiff,
        migrations: list[SchemaUpdateMigrationInfo],
        limit: list[str],
        user_id: str,
        manage_rollback: bool,
        step_id: str,
        node_scope: MigrationNodeScope,
        operation_ats: Sequence[Timestamp],
    ) -> str: ...


class StepRecordStore(Protocol):
    """Writes the status of a stored step; each write returns whether the step is stored."""

    async def mark_step_running(self, *, step_id: str, at: Timestamp) -> bool: ...

    async def mark_step_applied(self, *, step_id: str) -> bool: ...


@dataclass(frozen=True)
class StepRun:
    step_id: str
    at: Timestamp
    """The timestamp of every graph write of the step."""


class SchemaReplayStepRunner:
    """Runs one planned step on its target branch, and keeps the status of the step's record in step with the result.

    It validates no constraint and never rolls back.
    """

    def __init__(
        self,
        candidate_builder: SchemaCandidateBuilder,
        executor: StepSchemaUpdateExecutor,
        migration_runner: SchemaUpdateMigrationRunner,
        step_records: StepRecordStore,
        schema_manager: SchemaManager,
    ) -> None:
        self.candidate_builder = candidate_builder
        self.executor = executor
        self.migration_runner = migration_runner
        self.step_records = step_records
        self.schema_manager = schema_manager

    async def run(
        self,
        *,
        step_id: str,
        step: PlannedStep,
        target_branch: Branch,
        at: Timestamp,
        node_scope: MigrationNodeScope,
        operation_ats: Sequence[Timestamp],
        context: InfrahubContext,
        user_id: str,
    ) -> StepRun:
        """Store the step as running at `at`, save its schema and run its migrations or run its migrations only, then store it as applied.

        A step with no operation to apply writes no status and runs nothing, and a step that only migrates and has no
        migration starts no migration.

        Args:
            target_branch: The branch whose graph the step writes, and whose registry schema a step that saves the
                schema is applied to.
            at: The timestamp of every graph write of the step.
            operation_ats: The timestamps of the earlier writes of the same operation, which the migrations receive.

        Raises:
            ValueError: When a step that only migrates holds no candidate.
            SchemaChangeStepNotFoundError: When the step is not stored, before any graph write when its running status
                cannot be written.
            ValidationError: When the candidate of a step that saves the schema has an error, after the step is stored
                as running and before any other graph write; the step stays `running` until the rollback of the merge
                closes it.
            MigrationError: When the migrations of a step that only migrates return errors.
            Exception: The error of the write of the running status, of the save or of the migrations, as it is.

        """
        step_run = StepRun(step_id=step_id, at=at)
        if not step.operations:
            return step_run
        planned = None if step.saves_schema else self._planned_schemas(step=step)

        if not await self.step_records.mark_step_running(step_id=step_id, at=at):
            raise SchemaChangeStepNotFoundError(step_id=step_id, status=SchemaChangeStepStatus.RUNNING.value)

        if planned is None:
            await self._save_and_migrate(
                step_id=step_id,
                step=step,
                target_branch=target_branch,
                at=at,
                node_scope=node_scope,
                operation_ats=operation_ats,
                context=context,
                user_id=user_id,
            )
        else:
            origin_schema, candidate = planned
            await self._migrate(
                step_id=step_id,
                origin_schema=origin_schema,
                candidate=candidate,
                target_branch=target_branch,
                at=at,
                node_scope=node_scope,
                operation_ats=operation_ats,
                context=context,
                user_id=user_id,
            )

        if not await self.step_records.mark_step_applied(step_id=step_id):
            raise SchemaChangeStepNotFoundError(step_id=step_id, status=SchemaChangeStepStatus.APPLIED.value)
        return step_run

    def _planned_schemas(self, *, step: PlannedStep) -> tuple[SchemaBranch, SchemaCandidate]:
        """Return the schema that a step which only migrates starts from, and its candidate.

        Raises:
            ValueError: When the step holds no candidate.

        """
        if step.origin_schema is None or step.candidate is None:
            schema_change = step.schema_change
            raise ValueError(
                f"The step of the schema change {schema_change.summary} (version {schema_change.version}) has no "
                "candidate to migrate"
            )
        return step.origin_schema, step.candidate

    async def _save_and_migrate(
        self,
        *,
        step_id: str,
        step: PlannedStep,
        target_branch: Branch,
        at: Timestamp,
        node_scope: MigrationNodeScope,
        operation_ats: Sequence[Timestamp],
        context: InfrahubContext,
        user_id: str,
    ) -> None:
        # The save finds the stored elements from the registry schema, which holds the IDs that the step before it saved.
        registry_schema = self.schema_manager.get_schema_branch(name=target_branch.name)
        candidate = self.candidate_builder.from_operations(
            branch_schema=registry_schema,
            operations=step.operations,
            default_branch_schema=registry_schema,
            enforce_update_support=step.schema_change.source != SchemaChangeSource.CORE_SCHEMA_UPDATE,
            operation_positions=step.operation_positions,
        )
        if candidate.validation.errors:
            raise ValidationError("; ".join(error.to_string() for error in candidate.validation.errors))
        # A copy, because the save changes the schema of the registry in place and the migrations read the schema from before it.
        origin_schema = registry_schema.duplicate()
        await self.executor.execute(
            branch=target_branch,
            origin_schema=origin_schema,
            rollback_schema=origin_schema,
            candidate_schema=candidate.schema,
            at=at,
            context=context,
            diff=candidate.validation.diff,
            migrations=candidate.validation.migrations,
            limit=candidate.validation.diff.all,
            user_id=user_id,
            manage_rollback=False,
            step_id=step_id,
            node_scope=node_scope,
            operation_ats=operation_ats,
        )

    async def _migrate(
        self,
        *,
        step_id: str,
        origin_schema: SchemaBranch,
        candidate: SchemaCandidate,
        target_branch: Branch,
        at: Timestamp,
        node_scope: MigrationNodeScope,
        operation_ats: Sequence[Timestamp],
        context: InfrahubContext,
        user_id: str,
    ) -> None:
        if not candidate.validation.migrations:
            return
        error_messages, exception = await self.migration_runner.run(
            branch=target_branch,
            origin_schema=origin_schema,
            candidate_schema=candidate.schema,
            at=at,
            migrations=candidate.validation.migrations,
            context=context,
            user_id=user_id,
            step_id=step_id,
            node_scope=node_scope,
            operation_ats=operation_ats,
        )
        if exception is not None:
            raise exception
        if error_messages:
            raise MigrationError(message=",\n".join(error_messages))
