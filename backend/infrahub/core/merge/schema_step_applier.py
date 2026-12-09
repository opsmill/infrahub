from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.core.migrations.schema.node_scope import BranchDiffNodesScope, CreatedNodesScope
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.enums import SchemaChangeValidationResult
from infrahub.core.schema_change.merge_application_repository import SchemaChangeCopy
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import MergeFinalCheckFailedError, MergeSchemaStepFailedError, SchemaChangeStepNotFoundError
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.models import SchemaDiff
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.models import SchemaChangeMigration
    from infrahub.core.schema_change.protocols import MergeApplicationStore
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.replay.step_runner import SchemaReplayStepRunner
    from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner
    from infrahub.core.schema_change.version_resolver import SchemaChangeVersionResolver
    from infrahub.lock import InfrahubLockRegistry

log = get_logger()

SCHEMA_SAVE_FAILED_PART = "the save of the schema"
STEP_STATUS_WRITE_FAILED_PART = "the write of its status"
STEP_MIGRATIONS_FAILED_PART = "its migrations"
METADATA_COPY_FAILED_PART = "the copy of the metadata of the schema"
FINAL_CHECK_FAILED_PART = "the final check"
COMPLETION_FAILED_PART = "the write of the schema changes of the default branch"


class SchemaVertexMetadataStore(Protocol):
    """Keeps the metadata of the schema vertices that a rollback restores."""

    async def copy_previous_metadata(self) -> None:
        """Keep the current `updated_at` and `updated_by` of every schema vertex as the values that a rollback restores."""
        ...


class MergeSchemaStepApplier:
    """Runs the planned steps of one merge after its graph merge, then validates the result and writes the schema changes of the default branch.

    It never rolls back: each error that it raises holds the timestamp of each step that started, which the rollback
    of the merge needs.
    """

    def __init__(
        self,
        step_runner: SchemaReplayStepRunner,
        validation_runner: StepValidationRunner,
        records: MergeApplicationStore,
        metadata_store: SchemaVertexMetadataStore,
        version_resolver: SchemaChangeVersionResolver,
        lock_registry: InfrahubLockRegistry,
        schema_manager: SchemaManager,
        source_branch: Branch,
        destination_branch: Branch,
        clock: Callable[[], Timestamp],
    ) -> None:
        self.step_runner = step_runner
        self.validation_runner = validation_runner
        self.records = records
        self.metadata_store = metadata_store
        self.version_resolver = version_resolver
        self.lock_registry = lock_registry
        self.schema_manager = schema_manager
        self.source_branch = source_branch
        self.destination_branch = destination_branch
        self.clock = clock

    async def apply(
        self, *, gate_result: MergeSchemaGateResult, merge_at: Timestamp, context: InfrahubContext, user_id: str
    ) -> SchemaDiff | None:
        """Run the steps of the merge, validate the schema of the default branch on every node, and complete the application.

        The steps that apply the schema changes of the default branch to the nodes of the branch run first, then the
        steps that apply the schema changes of the branch to the default branch. Each step gets a timestamp of its own,
        later than the merge timestamp and than the steps before it. A step with no operation is not run.

        Returns:
            What the merge changed in the schema of the default branch; `None`, with nothing done, when the merge has
            no application.

        Raises:
            ValueError: When the plan holds steps without the schema of the default branch at the time the branch was
                created, before any step runs.
            MergeSchemaStepFailedError: When a step, the copy of the metadata, the final check or the completion could
                not run; the error that it raised is the cause.
            MergeFinalCheckFailedError: When a validation of the final check did not pass.

        """
        if gate_result.application_id is None:
            return None
        ancestor_schema = gate_result.plan.ancestor_schema
        if ancestor_schema is None:
            raise ValueError(
                "The plan of a merge with steps needs the schema of the default branch at the time the branch was created"
            )
        schema_before = self.schema_manager.get_schema_branch(name=self.destination_branch.name).duplicate()

        step_timestamps = await self._run_steps(
            gate_result=gate_result, merge_at=merge_at, context=context, user_id=user_id
        )
        schema_after = self.schema_manager.get_schema_branch(name=self.destination_branch.name)
        await self._run_final_check(
            application_id=gate_result.application_id,
            ancestor_schema=ancestor_schema,
            final_schema=schema_after,
            step_timestamps=step_timestamps,
        )
        await self._complete(
            application_id=gate_result.application_id,
            gate_result=gate_result,
            step_timestamps=step_timestamps,
            user_id=user_id,
        )
        return schema_before.diff(other=schema_after)

    async def _run_steps(
        self, *, gate_result: MergeSchemaGateResult, merge_at: Timestamp, context: InfrahubContext, user_id: str
    ) -> list[Timestamp]:
        """Run each step that has an operation, and return the timestamp of each one, in their order.

        Raises:
            MergeSchemaStepFailedError: When a step or the copy of the metadata fails.

        """
        plan = gate_result.plan
        branch_nodes: MigrationNodeScope = BranchDiffNodesScope(diff_branch=self.source_branch.name)
        nodes_created_on_default_branch: MigrationNodeScope = CreatedNodesScope(
            branches=[self.destination_branch.name, GLOBAL_BRANCH_NAME],
            created_from=Timestamp(plan.branched_from).add(microseconds=1),
            created_to=merge_at,
        )
        scoped_steps = [
            *((step, branch_nodes) for step in plan.plan.default_on_branch),
            *((step, nodes_created_on_default_branch) for step in plan.plan.branch_on_default),
        ]

        step_timestamps: list[Timestamp] = []
        metadata_copied = False
        for step_id, (step, node_scope) in zip(gate_result.step_ids, scoped_steps, strict=True):
            if not step.operations:
                continue
            if step.saves_schema and not metadata_copied:
                await self._copy_metadata(step_timestamps=step_timestamps)
                metadata_copied = True
            operation_ats = [merge_at, *step_timestamps]
            at = self._timestamp_after(earlier=operation_ats[-1])
            step_timestamps.append(at)
            try:
                await self.step_runner.run(
                    step_id=step_id,
                    step=step,
                    target_branch=self.destination_branch,
                    at=at,
                    node_scope=node_scope,
                    operation_ats=operation_ats,
                    context=context,
                    user_id=user_id,
                )
            # A step raises the error of its save or of its migrations as it is, so no narrower type covers its failure.
            except Exception as exc:
                raise await self._step_failure(
                    step_id=step_id, step=step, error=exc, step_timestamps=step_timestamps
                ) from exc
        return step_timestamps

    def _timestamp_after(self, *, earlier: Timestamp) -> Timestamp:
        """Return the current time, or the microsecond after `earlier` when the clock does not read later than it."""
        now = self.clock()
        return now if now > earlier else earlier.add(microseconds=1)

    async def _copy_metadata(self, *, step_timestamps: Sequence[Timestamp]) -> None:
        try:
            await self.metadata_store.copy_previous_metadata()
        # The copy is a write of the database, whose errors are not a closed set.
        except Exception as exc:
            raise MergeSchemaStepFailedError(
                schema_change_summary=None,
                version=None,
                failed_part=METADATA_COPY_FAILED_PART,
                schema_path=None,
                step_timestamps=step_timestamps,
            ) from exc

    async def _step_failure(
        self, *, step_id: str, step: PlannedStep, error: Exception, step_timestamps: Sequence[Timestamp]
    ) -> MergeSchemaStepFailedError:
        """Build the error of a failed step, which names the part that failed and never holds the text of `error`."""
        failed_part = SCHEMA_SAVE_FAILED_PART if step.saves_schema else STEP_MIGRATIONS_FAILED_PART
        schema_path: SchemaPath | None = None
        if isinstance(error, SchemaChangeStepNotFoundError):
            failed_part = STEP_STATUS_WRITE_FAILED_PART
        else:
            failed_migration = await self._read_failed_migration(step_id=step_id)
            if failed_migration is not None:
                failed_part = f"the migration {failed_migration.migration_name}"
                schema_path = SchemaPath(
                    path_type=failed_migration.path_type,
                    schema_kind=failed_migration.schema_kind,
                    field_name=failed_migration.field_name,
                    property_name=failed_migration.property_name,
                )
        return MergeSchemaStepFailedError(
            schema_change_summary=step.schema_change.summary,
            version=step.schema_change.version,
            failed_part=failed_part,
            schema_path=schema_path,
            step_timestamps=step_timestamps,
        )

    async def _read_failed_migration(self, *, step_id: str) -> SchemaChangeMigration | None:
        """Return the migration record of the step that failed or did not end; raises nothing but cancellation."""
        try:
            return await self.records.get_failed_migration(step_id=step_id)
        # The read runs while the failure of the step is handled, and must not replace it with an error of the database.
        except Exception:
            log.exception("Could not read the failed migration of a step of a merge", step_id=step_id)
            return None

    async def _run_final_check(
        self,
        *,
        application_id: str,
        ancestor_schema: SchemaBranch,
        final_schema: SchemaBranch,
        step_timestamps: Sequence[Timestamp],
    ) -> None:
        """Validate every constraint that the schema changes of both sides bring, on every node, and store the outcomes.

        Raises:
            MergeSchemaStepFailedError: When the validations could not run or their outcomes could not be stored.
            MergeFinalCheckFailedError: When a validation did not pass, after its outcome was stored.

        """
        try:
            validation = ancestor_schema.validate_update(
                other=final_schema, diff=ancestor_schema.diff(other=final_schema), enforce_update_support=False
            )
            outcomes = await self.validation_runner.run(
                branch=self.destination_branch,
                schema=final_schema,
                validation=validation,
                skip=frozenset(),
                is_isolated=True,
            )
            await self.records.create_final_validation_records(application_id=application_id, validations=outcomes)
        # The validations run in a workflow and their outcomes are written to the database, so no narrower type covers both.
        except Exception as exc:
            raise MergeSchemaStepFailedError(
                schema_change_summary=None,
                version=None,
                failed_part=FINAL_CHECK_FAILED_PART,
                schema_path=None,
                step_timestamps=step_timestamps,
            ) from exc
        failed = [outcome for outcome in outcomes if outcome.result != SchemaChangeValidationResult.PASSED]
        if failed:
            raise MergeFinalCheckFailedError(outcomes=failed, step_timestamps=step_timestamps)

    async def _complete(
        self,
        *,
        application_id: str,
        gate_result: MergeSchemaGateResult,
        step_timestamps: Sequence[Timestamp],
        user_id: str,
    ) -> None:
        """Write one schema change on the default branch for each step that applied a schema change of the branch.

        Raises:
            MergeSchemaStepFailedError: When the write fails, or the application is not stored.

        """
        steps_on_default_branch = zip(
            gate_result.step_ids[len(gate_result.plan.plan.default_on_branch) :],
            gate_result.plan.plan.branch_on_default,
            strict=True,
        )
        applied = [(step_id, step) for step_id, step in steps_on_default_branch if step.operations]
        failure = MergeSchemaStepFailedError(
            schema_change_summary=None,
            version=None,
            failed_part=COMPLETION_FAILED_PART,
            schema_path=None,
            step_timestamps=step_timestamps,
        )
        try:
            # The versions of the copies follow the last one of the default branch, which a schema load could take otherwise.
            async with self.lock_registry.global_schema_lock():
                next_version = await self.version_resolver.resolve_next(branch=self.destination_branch)
                completed = await self.records.complete_merge_application(
                    application_id=application_id,
                    default_branch=self.destination_branch.name,
                    copies=[
                        SchemaChangeCopy(
                            step_id=step_id,
                            version=next_version.version + index,
                            operations=step.operations,
                            operation_positions=step.operation_positions,
                        )
                        for index, (step_id, step) in enumerate(applied)
                    ],
                    parent_id=next_version.parent_id,
                    user_id=user_id,
                )
        # The lock, the read of the version and the write each raise errors of their own, so no narrower type covers them.
        except Exception as exc:
            raise failure from exc
        if not completed:
            raise failure
