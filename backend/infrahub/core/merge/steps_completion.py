from __future__ import annotations

from abc import abstractmethod
from typing import TYPE_CHECKING, override

from infrahub.core.merge.schema_step_applier import StepsCompletion
from infrahub.core.schema_change.merge_application_repository import SchemaChangeCopy
from infrahub.exceptions import MergeSchemaStepFailedError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.schema_change.protocols import MergeApplicationStore
    from infrahub.core.schema_change.version_resolver import SchemaChangeVersionResolver
    from infrahub.core.timestamp import Timestamp
    from infrahub.lock import InfrahubLockRegistry

COMPLETION_FAILED_PART = "the write of the schema changes of the default branch"


class LockedStepsCompletion(StepsCompletion):
    """Completes the application of an operation under the global schema lock, with one error for every failure."""

    def __init__(self, lock_registry: InfrahubLockRegistry, failed_part: str) -> None:
        """Build the completion.

        Args:
            failed_part: The part that the error of a failed completion names.

        """
        self.lock_registry = lock_registry
        self.failed_part = failed_part

    @override
    async def complete(
        self,
        *,
        application_id: str,
        gate_result: MergeSchemaGateResult,
        step_timestamps: Sequence[Timestamp],
        user_id: str,
    ) -> None:
        """Write the schema changes of the operation and set its application to applied.

        Raises:
            MergeSchemaStepFailedError: When the write fails, or the application is not stored or not running.

        """
        failure = MergeSchemaStepFailedError(
            schema_change_summary=None,
            version=None,
            failed_part=self.failed_part,
            schema_path=None,
            step_timestamps=step_timestamps,
        )
        try:
            # A schema load could otherwise take a version that the write gives to a schema change.
            async with self.lock_registry.global_schema_lock():
                completed = await self._write(application_id=application_id, gate_result=gate_result, user_id=user_id)
        # The lock, the read of the version and the write each raise errors of their own, so no narrower type covers them.
        except Exception as exc:
            raise failure from exc
        if not completed:
            raise failure

    @abstractmethod
    async def _write(self, *, application_id: str, gate_result: MergeSchemaGateResult, user_id: str) -> bool:
        """Write the schema changes and the status of the application.

        Returns:
            Whether the application was set to applied; False, with nothing written, when it is not stored or not
            running.

        """
        ...


class MergeCompletion(LockedStepsCompletion):
    """Writes the schema changes that a merge applied to the default branch, and sets its application to applied."""

    def __init__(
        self,
        records: MergeApplicationStore,
        version_resolver: SchemaChangeVersionResolver,
        lock_registry: InfrahubLockRegistry,
        target_branch: Branch,
    ) -> None:
        super().__init__(lock_registry=lock_registry, failed_part=COMPLETION_FAILED_PART)
        self.records = records
        self.version_resolver = version_resolver
        self.target_branch = target_branch

    @override
    async def _write(self, *, application_id: str, gate_result: MergeSchemaGateResult, user_id: str) -> bool:
        """Write one schema change on the default branch for each step that applied a schema change of the branch."""
        steps_on_default_branch = zip(
            gate_result.step_ids[len(gate_result.plan.plan.default_on_branch) :],
            gate_result.plan.plan.branch_on_default,
            strict=True,
        )
        applied = [(step_id, step) for step_id, step in steps_on_default_branch if step.operations]
        next_version = await self.version_resolver.resolve_next(branch=self.target_branch)
        return await self.records.complete_merge_application(
            application_id=application_id,
            default_branch=self.target_branch.name,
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
