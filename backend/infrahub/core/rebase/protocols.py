from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.diff.merger.exclusion_plan import OwnerDiffResolution
    from infrahub.core.diff.model.path import (
        ConflictLevel,
        EnrichedDiffConflict,
        EnrichedDiffRoot,
        EnrichedDiffRootMetadata,
        TrackingId,
    )
    from infrahub.core.diff.query.filters import EnrichedDiffQueryFilters
    from infrahub.core.merge.application_closer import FailedMergeApplication
    from infrahub.core.merge.rollback_handler import PreMergeState
    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.models import SchemaBranchHash, SchemaDiff, SchemaUpdateMigrationInfo
    from infrahub.core.query.branch import BranchGetRebaseStartedQueryResult
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.timestamp import Timestamp

    from .branched_from_mover import BeforeMoveReading
    from .combined_schema import SchemasBeforeRebase
    from .stopped_rebase_ender import StoppedRebaseOutcome


class BranchRefreshAnnouncer(Protocol):
    """Tells the other workers to read the branches again."""

    async def announce(self) -> None:
        """Ask every other worker to read the branches again from the database."""
        ...


class BranchRefresher(Protocol):
    """Gives a branch object the values that the database holds for the branch."""

    async def refresh(self, *, branch: Branch) -> None:
        """Give the branch object each value that the database holds for the branch."""
        ...


class BranchChangesReader(Protocol):
    """Reads the changes of a branch that the events of its rebase describe."""

    async def read(self, *, diff: EnrichedDiffRootMetadata) -> EnrichedDiffRoot | None:
        """Return the changes of the branch that the diff holds, or none when no event of the rebase is sent."""
        ...


class ConflictLevelReader(Protocol):
    """Reads the conflicts of the stored diff of a branch, each with its level."""

    def get_all_conflicts_with_level_for_diff(
        self, *, diff_branch_name: str, tracking_id: TrackingId
    ) -> AsyncGenerator[tuple[str, ConflictLevel, EnrichedDiffConflict]]:
        """Yield the path, the level and the conflict of each conflict of the diff."""
        ...


class ConflictedDiffReader(ConflictLevelReader, Protocol):
    """Reads the conflicts and the nodes of the stored diff of a branch."""

    async def get_one(
        self, *, diff_branch_name: str, tracking_id: TrackingId, filters: EnrichedDiffQueryFilters
    ) -> EnrichedDiffRoot:
        """Return the nodes of the diff that the filters keep."""
        ...


class OwnerListResolutionReader(Protocol):
    """Reads the owner lists and the source lists that a rebase of a branch keeps."""

    async def read(self, *, branch: Branch) -> list[OwnerDiffResolution]:
        """Return the holders whose conflict on an owner list or a source list is resolved for the branch."""
        ...


class SchemaRebaser(Protocol):
    """Validates the data of one branch before its rebase, and migrates the branch afterwards."""

    async def validate_constraints(self, *, diff: EnrichedDiffRootMetadata) -> None:
        """Refuse the rebase for data that the schema after the rebase refuses.

        Raises:
            ValidationError: When a node violates a constraint, or when the validation of a constraint raised.

        """
        ...

    async def read_schemas_before_move(self) -> SchemasBeforeRebase | None:
        """Return the two schemas that the migrations start from, or none when the branch has the schema of the default branch."""
        ...

    async def migrate(
        self, *, schemas: SchemasBeforeRebase | None, rebase_at: Timestamp, context: InfrahubContext, user_id: str
    ) -> list[SchemaUpdateMigrationInfo]:
        """Run the migrations that the rebased branch needs, and return them; with no schemas, nothing runs.

        Raises:
            MigrationError: When a migration failed.

        """
        ...


class StoredSchemaStore(Protocol):
    """Reads and changes the schema that the database holds for a branch."""

    async def read(self, *, branch: Branch) -> SchemaBranch:
        """Return the kinds of the branch with their stored values: no generated kind and no inherited field."""
        ...

    async def save(
        self, *, schema: SchemaBranch, diff: SchemaDiff, branch: Branch, at: Timestamp, user_id: str
    ) -> None:
        """Write what the difference names, with its values in the schema, at the time given."""
        ...


class GraphRebaser(Protocol):
    """Runs the passes of a rebase over the edges of a branch; each pass returns the number of edges that it changed."""

    async def move(self, *, branch: Branch, at: Timestamp) -> int:
        """Set the start time of each edge of the branch that is open at the rebase time to that time."""
        ...

    async def restore(self, *, branch: Branch) -> int:
        """Set the start time of each edge that the move changed back to the time from before the move."""
        ...

    async def delete_closed_edges(self, *, branch: Branch, at: Timestamp) -> int:
        """Delete each edge of the branch that ends before the rebase time."""
        ...

    async def remove_start_times(self, *, branch: Branch) -> int:
        """Remove the start time from before the move from each edge of the branch that holds one."""
        ...


class BranchMover(Protocol):
    """Moves the `branched_from` of a rebased branch, with the writes that must commit together with it."""

    async def read_before_move(
        self,
        *,
        branch: Branch,
        previous_branched_from: Timestamp,
        rebase_at: Timestamp,
    ) -> BeforeMoveReading:
        """Return what the move writes again or checks, read before the edges of the branch move."""
        ...

    async def move(
        self,
        *,
        branch: Branch,
        reading: BeforeMoveReading,
        rebase_at: Timestamp,
        user_id: str,
    ) -> None:
        """Set the `branched_from` of the branch to the rebase time and save the branch."""
        ...


class RollbackHandler(Protocol):
    """Reverts a rebase that failed after the first batch of its move can have committed."""

    async def rollback(
        self,
        *,
        step_timestamps: Sequence[Timestamp],
        pre_merge_state: PreMergeState,
        application: FailedMergeApplication | None,
        user_id: str,
    ) -> bool:
        """Revert what the rebase wrote, and return whether the branch has the state from before the rebase again."""
        ...


class RollbackHandlerBuilder(Protocol):
    """Builds the rollback handler of one rebase, once the caller holds the rebase lock of the branch."""

    def __call__(self, *, branch: Branch, branched_from: Timestamp) -> RollbackHandler:
        """Return the handler that reverts the rebase of the branch.

        Args:
            branch: The branch whose rebase is reverted. The handler changes and saves this object.
            branched_from: The `branched_from` of the branch from before the rebase.

        """
        ...


class SchemaGate(Protocol):
    """Decides whether the schema changes of both branches and the data of the branch accept a rebase."""

    async def check(self, *, merge_at: Timestamp, user_id: str) -> MergeSchemaGateResult:
        """Return the steps of the rebase at `merge_at`, and store its application when there is a step.

        Raises:
            MergeSchemaChangesRefusedError: When a step, a rename or a step validation refuses the rebase.
            MergeRefusedError: When a conflict of the data or a violation of a data constraint refuses the rebase.
            ImpactValidationError: When a validation could not run and no step validation had failed.

        """
        ...


class StepApplier(Protocol):
    """Runs the planned steps of a rebase on the branch that moved, then sets the application of the rebase to applied."""

    async def apply(
        self, *, gate_result: MergeSchemaGateResult, merge_at: Timestamp, context: InfrahubContext, user_id: str
    ) -> SchemaDiff | None:
        """Return what the steps changed in the schema of the branch, or none when the rebase has no application.

        Raises:
            MergeSchemaStepFailedError: When a step, the final check or the completion could not run.
            MergeFinalCheckFailedError: When the final check did not pass.

        """
        ...


class StepApplierBuilder(Protocol):
    """Builds the component that runs the steps of a rebase, once the caller holds the rebase lock of the branch."""

    def __call__(self, *, branched_from: Timestamp) -> StepApplier:
        """Return the component for a branch whose `branched_from` before the rebase is the one given."""
        ...


class RebaseEnder(Protocol):
    """Ends a rebase that no worker continues."""

    async def end(self, *, branch: Branch, user_id: str) -> StoppedRebaseOutcome:
        """End the rebase whose start time the branch holds, for a caller that holds only the rebase lock of the branch."""
        ...

    async def end_under_graph_lock(self, *, branch: Branch, failure: str, user_id: str) -> StoppedRebaseOutcome:
        """End the rebase whose start time the branch holds, for a caller that also holds the global graph lock.

        Args:
            failure: What failed in the rebase, as one or more sentences, which the application of a rebase that is
                rolled back stores.

        """
        ...


class RebaseStateStore(Protocol):
    """Writes the status of a branch with the two properties of its rebase, and reads the branches as the database holds them."""

    async def refresh(self, *, branch: Branch) -> None:
        """Give the branch object each value that the database holds for the branch.

        Raises:
            BranchNotFoundError: When the database holds no branch of that name, or the branch is being deleted.

        """
        ...

    async def start(self, *, branch: Branch, at: Timestamp) -> None:
        """Store the status of the branch as its status from before, then set `NEED_REBASE` and the start time.

        Raises:
            ValueError: When the database holds the start time of a rebase for the branch. Nothing is written.
            ValidationError: When the status that the database holds for the branch accepts no rebase, such as
                `MERGING`, or when the start time is not later than the stored `branched_from`. Nothing is written.

        """
        ...

    async def restore(self, *, branch: Branch, user_id: str) -> None:
        """Set the status that the branch had before the rebase, and clear the start time and the status from before.

        Raises:
            ValueError: When the database holds no status from before a rebase for the branch. Nothing is written.

        """
        ...

    async def restore_with_branched_from(self, *, branch: Branch, branched_from: Timestamp, user_id: str) -> None:
        """Set the `branched_from` given and the status that the branch had before the rebase, and clear the start time and the status from before.

        Raises:
            ValueError: When the database holds no status from before a rebase for the branch. Nothing is written.

        """
        ...

    async def open(self, *, branch: Branch, schema_hash: SchemaBranchHash, user_id: str) -> None:
        """Set `OPEN` and the schema hash on the branch, and clear the start time and the status from before."""
        ...

    async def open_unless_upgrade_needed(self, *, branch: Branch, schema_hash: SchemaBranchHash, user_id: str) -> None:
        """Set the schema hash on the branch, and `OPEN` unless its status from before the rebase is `NEED_UPGRADE_REBASE`."""
        ...

    def cache_branch_object(self, *, branch: Branch) -> None:
        """Replace the cached copy of the branch with the branch object itself."""
        ...

    async def list_started(self) -> list[BranchGetRebaseStartedQueryResult]:
        """Return the name and the start time of the rebase of each branch that holds one, in the order of the names.

        A branch that is being deleted is left out.
        """
        ...
