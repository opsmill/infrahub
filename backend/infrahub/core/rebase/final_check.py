from __future__ import annotations

from typing import TYPE_CHECKING, override

from infrahub.core.merge.schema_step_applier import StepsFinalCheck
from infrahub.core.merge.steps_final_check import FINAL_CHECK_FAILED_PART
from infrahub.exceptions import MergeFinalCheckFailedError, MergeSchemaStepFailedError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema_change.applier import SchemaProcessor
    from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
    from infrahub.core.schema_change.protocols import StoredSchemaReader
    from infrahub.core.timestamp import Timestamp


class RebaseFinalCheck(StepsFinalCheck):
    """Compares the schema that the steps of a rebase leave on the branch with the planned one, then checks the data."""

    def __init__(
        self,
        schema_reader: StoredSchemaReader,
        schema_processor: SchemaProcessor,
        schema_comparer: SchemaCandidateComparer,
        schema_manager: SchemaManager,
        branch: Branch,
        data_check: StepsFinalCheck,
    ) -> None:
        """Build the check.

        Args:
            schema_processor: Gives a planned schema the form that its save leaves, without the kinds marked absent.
            data_check: Validates the nodes of the branch against the schema that the registry holds for it. It runs
                only when the stored schema is the planned one.

        """
        self.schema_reader = schema_reader
        self.schema_processor = schema_processor
        self.schema_comparer = schema_comparer
        self.schema_manager = schema_manager
        self.branch = branch
        self.data_check = data_check

    @override
    async def check(
        self,
        *,
        application_id: str,
        gate_result: MergeSchemaGateResult,
        step_timestamps: Sequence[Timestamp],
    ) -> None:
        """Load the stored schema of the branch into the registry, compare it with the plan, then check the data.

        The read validates the stored schema. The IDs of the kinds and of their attributes and relationships are not
        compared.

        Raises:
            ValueError: When the plan holds a refused step, before the read.
            MergeSchemaStepFailedError: When the stored schema cannot be read or is not valid, or when the check of the
                data could not run.
            MergeFinalCheckFailedError: When the stored schema is not the planned schema, or when a validation of the
                data did not pass.

        """
        planned_schema = gate_result.plan.plan.final_schema
        if planned_schema is None:
            raise ValueError("The final check of a rebase needs a plan without a refused step")
        try:
            stored_schema = await self.schema_reader.load_schema(branch=self.branch)
        # The read raises the errors of the database and those of the validation of a schema, which share no narrower type.
        except Exception as exc:
            raise MergeSchemaStepFailedError(
                schema_change_summary=None,
                version=None,
                failed_part=FINAL_CHECK_FAILED_PART,
                schema_path=None,
                step_timestamps=step_timestamps,
            ) from exc
        self.schema_manager.set_schema_branch(name=self.branch.name, schema=stored_schema)
        expected_schema = planned_schema.duplicate(name=self.branch.name)
        self.schema_processor.process(schema=expected_schema, default_branch_schema=expected_schema)
        differing_kinds = self.schema_comparer.differing_kinds(
            direct_load_schema=expected_schema, applied_schema=stored_schema
        )
        if differing_kinds:
            raise MergeFinalCheckFailedError(
                outcomes=(), differing_kinds=differing_kinds, step_timestamps=step_timestamps
            )
        await self.data_check.check(
            application_id=application_id, gate_result=gate_result, step_timestamps=step_timestamps
        )
