from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.exceptions import (
    GRAPH_MERGE_FAILED_REASON,
    MergeConstraintsViolatedError,
    MergeFailedError,
    ValidationError,
)
from infrahub.log import get_logger

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.diff.coordinator import DiffCoordinator
    from infrahub.core.diff.diff_locker import DiffLocker
    from infrahub.core.diff.merger.merger import DiffMerger
    from infrahub.core.merge.constraints import MergeConstraintValidator
    from infrahub.core.merge.schema_gate import MergeSchemaGate, MergeSchemaGateResult
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.timestamp import Timestamp
    from infrahub.log import InfrahubLogger


class GraphMerger:
    """Check the merge of a source branch into its destination, then apply its graph merge."""

    def __init__(
        self,
        source_branch: Branch,
        destination_branch: Branch,
        diff_coordinator: DiffCoordinator,
        diff_merger: DiffMerger,
        diff_locker: DiffLocker,
        schema_gate: MergeSchemaGate,
        constraint_validator: MergeConstraintValidator,
        logger: InfrahubLogger | None = None,
    ) -> None:
        self.source_branch = source_branch
        self.destination_branch = destination_branch
        self.diff_coordinator = diff_coordinator
        self.diff_merger = diff_merger
        self.diff_locker = diff_locker
        self.schema_gate = schema_gate
        self.constraint_validator = constraint_validator
        self.log = logger or get_logger()

    async def merge(self, at: Timestamp, user_id: str = SYSTEM_USER_ID) -> MergeSchemaGateResult:
        """Merge the data of the current branch into the default branch, and leave out the vertices that store the schema.

        The checks run before the first write to the default branch, in this order: the schema changes of both
        branches and the conflicts of the diff, then the constraints that the data diff raises.

        Returns:
            What the checks of the schema changes planned and stored, which the steps that follow the graph merge run.

        Raises:
            ValidationError: When the source branch is the default branch.
            ValueError: When the plan that the checks accepted holds no schema for the default branch.
            MergeSchemaChangesRefusedError: When the schema changes of the branch refuse the merge.
            MergeRefusedError: When the diff holds a conflict that the entry point of the merge does not accept.
            MergeConflictsUnresolvedError: When the branch has conflicts that are not resolved.
            MergeConstraintsViolatedError: When the merged state would violate a constraint.
            MergeFailedError: When the underlying graph merge raises an exception.

        """
        if self.source_branch.name == self.destination_branch.name:
            raise ValidationError(f"Unable to merge the branch '{self.source_branch.name}' into itself")
        self.log.info("Updating diff for merge")
        await self.diff_coordinator.update_branch_diff(
            base_branch=self.destination_branch, diff_branch=self.source_branch
        )
        self.log.info("Diff updated for merge")

        self.log.info("Acquiring diff lock for merge")
        async with self.diff_locker.acquire_lock(
            target_branch_name=self.destination_branch.name,
            source_branch_name=self.source_branch.name,
            is_incremental=False,
        ):
            self.log.info("Diff lock acquired for merge")

            # Pre-merge gates run before the graph is mutated, under the diff lock and against the
            # freshly-recomputed diff, so a violation introduced after a proposed change's pipeline ran
            # (e.g. another branch merging the same unique value) is still caught.
            gate_result = await self.schema_gate.check(merge_at=at, user_id=user_id)
            final_schema = gate_result.plan.plan.final_schema
            if final_schema is None:
                raise ValueError("The plan of a merge that its checks accepted holds no schema for the default branch")
            await self._validate_constraints(candidate_schema=final_schema)

            try:
                await self.diff_merger.merge_graph(at=at, user_id=user_id, excluded_kinds=INTERNAL_SCHEMA_NODE_KINDS)
            except Exception as exc:
                # Rollback is handled outside of this class b/c there is more than just the graph changes to revert
                self.log.exception("Graph merge failed")
                raise MergeFailedError(branch_name=self.source_branch.name, reason=GRAPH_MERGE_FAILED_REASON) from exc
        return gate_result

    async def _validate_constraints(self, candidate_schema: SchemaBranch) -> None:
        """Raise if the data changes of the branch would violate a constraint of the schema that the merge ends with.

        Raises:
            MergeConstraintsViolatedError: When the merged state would violate a constraint.

        """
        result = await self.constraint_validator.validate(candidate_schema=candidate_schema)
        if result.violations:
            raise MergeConstraintsViolatedError(violations=result.violations, schema_conflicts=result.schema_conflicts)
