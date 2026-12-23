from __future__ import annotations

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


class MergeCompletion(StepsCompletion):
    """Writes the schema changes that a merge applied to the default branch, and sets its application to applied."""

    def __init__(
        self,
        records: MergeApplicationStore,
        version_resolver: SchemaChangeVersionResolver,
        lock_registry: InfrahubLockRegistry,
        target_branch: Branch,
    ) -> None:
        self.records = records
        self.version_resolver = version_resolver
        self.lock_registry = lock_registry
        self.target_branch = target_branch

    @override
    async def complete(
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
                next_version = await self.version_resolver.resolve_next(branch=self.target_branch)
                completed = await self.records.complete_merge_application(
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
        # The lock, the read of the version and the write each raise errors of their own, so no narrower type covers them.
        except Exception as exc:
            raise failure from exc
        if not completed:
            raise failure
