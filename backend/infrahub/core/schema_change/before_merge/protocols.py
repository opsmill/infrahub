from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.merge.constraints import ConflictedField, MergeConstraintValidationResult
    from infrahub.core.migrations.schema.node_scope import BranchDiffNodesScope, CreatedNodesScope, MigrationNodeScope
    from infrahub.core.models import SchemaUpdateConstraintInfo
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.before_merge.models import (
        BeforeMergeMigrationCounts,
        BeforeMergeNodeIds,
        BeforeMergeReading,
        BeforeMergeResult,
        BeforeMergeStepValidation,
        BeforeMergeValidation,
    )
    from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecords
    from infrahub.core.schema_change.before_merge.state_reader import BeforeMergeCalculationState
    from infrahub.core.schema_change.models import SchemaChangeImpact
    from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictSelections
    from infrahub.core.schema_change.replay.planner import SchemaReplayPlan
    from infrahub.core.schema_change.replay.renamed_field_detector import RenamedFieldRefusal
    from infrahub.core.schema_change.replay.renamed_kind_node_detector import RenamedKindNodeRefusal
    from infrahub.core.timestamp import Timestamp
    from infrahub.lock import InfrahubLock


class BeforeMergeResultStore(Protocol):
    """Replace the result in one write at merge time."""

    async def store_done(self, *, branch: str, records: BeforeMergeRecords) -> None: ...


class BeforeMergeResultSource(Protocol):
    async def get(self, *, branch: str) -> SchemaChangeImpact | None: ...


class BeforeMergeCalculationStore(BeforeMergeResultSource, Protocol):
    """A worker may update only its own running calculation."""

    async def set_stage(self, *, impact_id: str, stage: str) -> bool: ...

    async def complete(self, *, impact_id: str, records: BeforeMergeRecords) -> bool: ...

    async def fail(self, *, impact_id: str, error: str) -> bool: ...


class BeforeMergeRequestStore(BeforeMergeResultSource, Protocol):
    """Start a calculation and record the outcome of submitting its task."""

    async def start(
        self, *, branch: str, at: Timestamp, user_id: str, expected_impact_id: str | None
    ) -> str | None: ...

    async def set_task(self, *, impact_id: str, task_id: str) -> bool: ...

    async def fail(self, *, impact_id: str, error: str) -> bool: ...


class BranchMergeTaskFinder(Protocol):
    """Find the task of a merge in progress on the branch."""

    async def find_running(self, *, branch_name: str) -> str | None: ...


class OpenProposedChangeSource(Protocol):
    async def find_open_ids(self, *, source_branch: str) -> list[str]: ...


class BeforeMergeCalculationStateSource(Protocol):
    async def read(self, *, record: SchemaChangeImpact) -> BeforeMergeCalculationState: ...


class RenamedFieldDetector(Protocol):
    async def detect(self, *, plan: SchemaReplayPlan, branch: Branch) -> list[RenamedFieldRefusal]: ...


class RenamedKindDetector(Protocol):
    async def detect(
        self, *, plan: SchemaReplayPlan, ancestor_schema: SchemaBranch | None, branch: Branch
    ) -> list[RenamedKindNodeRefusal]: ...


class MergeConstraintReader(Protocol):
    async def read_constraints(
        self, *, plan: SchemaReplayPlan
    ) -> tuple[tuple[SchemaUpdateConstraintInfo, ...], frozenset[ConflictedField]]: ...


class MergeScopeResolver(Protocol):
    def merge_scopes(
        self, *, branch: Branch, default_branch: Branch, at: Timestamp
    ) -> tuple[BranchDiffNodesScope, CreatedNodesScope]: ...

    async def resolve(self, *, scope: MigrationNodeScope) -> list[str]: ...


class ConflictSelectionReader(Protocol):
    async def read(self, *, branch: Branch) -> SchemaConflictSelections: ...


class DataConstraintValidator(Protocol):
    async def validate(
        self,
        *,
        constraints: tuple[SchemaUpdateConstraintInfo, ...],
        conflicted_fields: frozenset[ConflictedField],
        schema: SchemaBranch,
    ) -> MergeConstraintValidationResult: ...


class UpdatedBranchDiff(Protocol):
    @property
    def to_time(self) -> Timestamp:
        """The time up to which the diff holds the changes of both branches."""
        ...


class BranchDiffUpdater(Protocol):
    async def update_branch_diff(self, *, base_branch: Branch, diff_branch: Branch) -> UpdatedBranchDiff: ...


class BranchDiffLocker(Protocol):
    def acquire_lock(
        self, *, target_branch_name: str, source_branch_name: str, is_incremental: bool
    ) -> InfrahubLock: ...


class BeforeMergeReadingSource(Protocol):
    async def read(
        self, *, source_branch: Branch, destination_branch: Branch, at: Timestamp | None = None
    ) -> BeforeMergeReading: ...


class BeforeMergeNodeIdSource(Protocol):
    async def read(self, *, reading: BeforeMergeReading) -> BeforeMergeNodeIds: ...


class BeforeMergeValidator(Protocol):
    async def validate_steps(
        self, *, reading: BeforeMergeReading, user_id: str
    ) -> tuple[BeforeMergeStepValidation, ...]: ...

    async def validate_data(self, *, reading: BeforeMergeReading) -> MergeConstraintValidationResult | None: ...


class BeforeMergeCounter(Protocol):
    async def count(
        self, *, reading: BeforeMergeReading, validation: BeforeMergeValidation, node_ids: BeforeMergeNodeIds
    ) -> BeforeMergeMigrationCounts: ...


class BeforeMergeRecordSource(Protocol):
    def build(self, *, result: BeforeMergeResult, user_id: str) -> BeforeMergeRecords: ...
