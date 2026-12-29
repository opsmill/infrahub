from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from infrahub.core.schema_change.enums import SchemaChangeStepStatus
from infrahub.exceptions import SchemaChangeStepNotFoundError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.replay.step_migrator import StepMigrator
    from infrahub.core.timestamp import Timestamp


class StepRecordStore(Protocol):
    """Writes the status of a stored step; each write returns whether the step is stored."""

    async def mark_step_running(self, *, step_id: str, at: Timestamp) -> bool: ...

    async def mark_step_applied(self, *, step_id: str) -> bool: ...


class StepSchemaSaver(Protocol):
    """Saves the schema of a step on its target branch and runs its migrations, with every write stamped at one timestamp."""

    async def save_and_migrate(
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
    ) -> None: ...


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
        self, schema_saver: StepSchemaSaver, step_migrator: StepMigrator, step_records: StepRecordStore
    ) -> None:
        self.schema_saver = schema_saver
        self.step_migrator = step_migrator
        self.step_records = step_records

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
            SchemaChangeStepNotFoundError: When the step is not stored or its application is not running, before any
                graph write when its running status cannot be written.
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
            await self.schema_saver.save_and_migrate(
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
            await self.step_migrator.migrate(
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
