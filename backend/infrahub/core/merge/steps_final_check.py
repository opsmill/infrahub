from __future__ import annotations

from typing import TYPE_CHECKING, override

from infrahub.core.merge.schema_step_applier import StepsFinalCheck
from infrahub.core.schema_change.enums import SchemaChangeValidationResult
from infrahub.exceptions import MergeFinalCheckFailedError, MergeSchemaStepFailedError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema_change.protocols import MergeApplicationStore
    from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner
    from infrahub.core.timestamp import Timestamp

FINAL_CHECK_FAILED_PART = "the final check"


class MergeFinalCheck(StepsFinalCheck):
    """Validates what both sides of a merge or a rebase changed in the schema of the target branch, on every node of that branch."""

    def __init__(
        self,
        validation_runner: StepValidationRunner,
        records: MergeApplicationStore,
        schema_manager: SchemaManager,
        target_branch: Branch,
    ) -> None:
        self.validation_runner = validation_runner
        self.records = records
        self.schema_manager = schema_manager
        self.target_branch = target_branch

    @override
    async def check(
        self, *, application_id: str, gate_result: MergeSchemaGateResult, step_timestamps: Sequence[Timestamp]
    ) -> None:
        """Validate every constraint that the schema changes of both sides bring, on every node, and store the outcomes.

        Raises:
            ValueError: When the plan does not hold the schema of the default branch at the time the branch was created.
            MergeSchemaStepFailedError: When the validations could not run or their outcomes could not be stored.
            MergeFinalCheckFailedError: When a validation did not pass, after its outcome was stored.

        """
        ancestor_schema = gate_result.plan.ancestor_schema
        if ancestor_schema is None:
            raise ValueError(
                "The final check of the data needs the schema of the default branch at the time the branch was created"
            )
        final_schema = self.schema_manager.get_schema_branch(name=self.target_branch.name)
        try:
            validation = ancestor_schema.validate_update(
                other=final_schema, diff=ancestor_schema.diff(other=final_schema), enforce_update_support=False
            )
            outcomes = await self.validation_runner.run(
                branch=self.target_branch,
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
            raise MergeFinalCheckFailedError(outcomes=failed, differing_kinds=(), step_timestamps=step_timestamps)
