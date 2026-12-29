from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Mapping, Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import (
        DataConflictPath,
        EnrichedDiffConflict,
        NodeDiffFieldSummary,
        TrackingId,
    )
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.migrations.query.selection import MigrationKindCount
    from infrahub.core.models import SchemaDiff, SchemaUpdateMigrationInfo, SchemaUpdateValidationResult
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema import SchemaRoot
    from infrahub.core.schema.cleared_fields import SchemaFieldClears
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeStepDirection
    from infrahub.core.schema_change.impact.branch_schema_reader import BranchSchemaState
    from infrahub.core.schema_change.impact.impact_builder import BuiltImpact, ImpactCalculationFacts
    from infrahub.core.schema_change.kind_node_change_repository import KindNodeChanges
    from infrahub.core.schema_change.merge_application_repository import (
        CreatedMergeApplication,
        MergeApplicationRecord,
        SchemaChangeCopy,
    )
    from infrahub.core.schema_change.models import (
        SchemaChangeImpact,
        SchemaChangeMigration,
        StagedOperationProblem,
    )
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
    from infrahub.core.schema_change.replay.planner import PlannedStep, StoredSchemaChange
    from infrahub.core.schema_change.replay.renamed_kind_node_detector import NodeEdgeStatuses
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.schema_change.repository import (
        StagedSchemaChange,
        StagedSchemaChangeState,
        StagedSchemaVersion,
        StartedApply,
    )
    from infrahub.core.schema_change.staging.apply_state import StagedApplyState
    from infrahub.core.schema_change.staging.calculator import StagedImpactOutcome
    from infrahub.core.schema_change.staging.operation_checker import StagedOperationCheck
    from infrahub.core.schema_change.staging.stager import StagingCandidate
    from infrahub.core.timestamp import Timestamp
    from infrahub.events import EventMeta


class BranchDiffReader(Protocol):
    """Reads the stored diff of a branch against the default branch."""

    def get_all_conflicts_for_diff(
        self, *, diff_branch_name: str, tracking_id: TrackingId
    ) -> AsyncGenerator[tuple[str, EnrichedDiffConflict]]:
        """Yield the path and the conflict of each conflict of the diff."""
        ...

    def get_data_conflicts_for_diff(
        self, *, diff_branch_name: str, tracking_id: TrackingId
    ) -> AsyncGenerator[tuple[DataConflictPath, EnrichedDiffConflict]]:
        """Yield the node and the field of each conflict of the diff that is on a node, with the conflict."""
        ...

    async def get_node_field_summaries(
        self, *, diff_branch_name: str, tracking_id: TrackingId
    ) -> list[NodeDiffFieldSummary]: ...

    async def get_created_node_uuids(
        self, *, diff_branch_name: str, tracking_id: TrackingId, node_ids: Sequence[str]
    ) -> list[str]:
        """Return the UUIDs among `node_ids` of the nodes that the branch created: the diff holds them with the action added only."""
        ...


class RenamedKindNodeChangeReader(Protocol):
    """Reads the nodes of the kinds that one side of a merge renamed, which the other side changed after `branched_from`.

    Only nodes that were on the default branch at `branched_from` count; each read returns one entry for each kind that
    has such a node, with the first `max_listed` nodes in the order of their IDs and their total.
    """

    async def get_nodes_changed_on_default_branch(
        self, *, kinds: Sequence[str], branched_from: Timestamp, max_listed: int
    ) -> list[KindNodeChanges]:
        """Return the nodes that the default branch deleted, gave an attribute or gave a peer; a peer that it removed is not read."""
        ...

    async def get_nodes_changed_on_branch(
        self,
        *,
        kinds: Sequence[str],
        branch: str,
        branched_from: Timestamp,
        edge_statuses: NodeEdgeStatuses,
        max_listed: int,
    ) -> list[KindNodeChanges]:
        """Return the nodes whose vertex has an edge of the branch with one of these types and statuses, each node once."""
        ...


class StoredSchemaReader(Protocol):
    """Reads the schema of a branch that the database holds."""

    async def load_schema(self, *, branch: Branch, at: Timestamp | None = None) -> SchemaBranch:
        """Return the schema that the database holds for `branch` at `at`, or now when `at` is not given."""
        ...


class MergeSchemaPlanSource(Protocol):
    """Plans the steps that the merge of a branch into the default branch applies; it writes nothing."""

    async def build(self, *, branch: Branch, default_branch: Branch, at: Timestamp) -> MergeSchemaPlan:
        """Plan the steps from the schema changes applied at or before `at` and the schemas of both branches at that time."""
        ...


class MergeApplicationStore(Protocol):
    """Writes and reads the application of a merge, which records the steps of the merge and what they ran."""

    async def delete_unapplied_merge_applications(self, *, branch: str, batch_size: int) -> int:
        """Delete the applications of the merges of a branch that are not applied, and return how many were deleted."""
        ...

    async def delete_merge_applications(self, *, branch: str, batch_size: int) -> int:
        """Delete the applications of the operation for a branch, whatever their status, and return how many were deleted."""
        ...

    async def create_merge_application(
        self,
        *,
        target_branch: str,
        source_branch: str,
        branched_from: Timestamp,
        at: Timestamp,
        steps: Sequence[PlannedStep],
        user_id: str,
    ) -> CreatedMergeApplication:
        """Create the running application of the operation at `at`, with one step for each planned step, in their order.

        Args:
            branched_from: The `branched_from` of the branch of the user before the operation; only the application of
                a rebase stores it.

        """
        ...

    async def close_merge_application(
        self, *, application_id: str, status: SchemaChangeApplicationStatus, error: str, user_id: str
    ) -> bool:
        """Set the application to refused, failed or rolled back with its error, and return whether it is stored."""
        ...

    async def create_step_validation_records(self, *, validations: Mapping[str, Sequence[ValidationOutcome]]) -> None:
        """Create one validation record under each step for each of its outcomes, given by the ID of the step."""
        ...

    async def create_final_validation_records(
        self, *, application_id: str, validations: Sequence[ValidationOutcome]
    ) -> None:
        """Create one validation record under the application for each outcome, in their order."""
        ...

    async def complete_merge_application(
        self,
        *,
        application_id: str,
        default_branch: str,
        copies: Sequence[SchemaChangeCopy],
        parent_id: str | None,
        user_id: str,
    ) -> bool:
        """Set the running application to applied and write the copies on the default branch, and return whether that was done."""
        ...

    async def get_failed_migration(self, *, step_id: str) -> SchemaChangeMigration | None:
        """Return the first migration record of the step that failed or did not end, or none."""
        ...

    async def get_merge_application(self, *, branch: str, merge_at: Timestamp) -> MergeApplicationRecord | None:
        """Return the application of the merge of a branch whose timestamp is `merge_at`, with its steps, or none."""
        ...

    async def get_latest_merge_application(self, *, branch: str) -> MergeApplicationRecord | None:
        """Return the application of the most recent operation of a branch, whatever its status, with its steps, or none."""
        ...

    async def undo_merge_completion(self, *, application_id: str) -> bool:
        """Delete the schema changes that the completion wrote on the default branch, and return whether the application is stored."""
        ...


class StagedSchemaChangeReader(Protocol):
    """Reads the schema change that is staged on a branch."""

    async def get_staged_schema_change(self, *, branch: str) -> StagedSchemaChangeState | None:
        """Return the staged schema change of a branch with its operations in their stored order, or none."""
        ...


class StagedSchemaVersionReader(Protocol):
    """Reads what the staged schema of a branch is built from."""

    async def get_staged_schema_version(self, *, branch: str, default_branch: str) -> StagedSchemaVersion:
        """Return the schema hashes that the branch and the default branch store, and the ID of its staged schema change.

        Raises:
            BranchNotFoundError: When the database does not hold the branch, or the branch is being deleted.
            ValueError: When a stored schema hash cannot be read.

        """
        ...


class BeforeMergeVersionReader(StagedSchemaVersionReader, Protocol):
    async def get_highest_applied_versions(self, *, branches: Sequence[str]) -> dict[str, int | None]: ...


class StagedSchemaChangeWriter(Protocol):
    """Stores the schema change staged on a branch, in place of the one the branch holds."""

    async def stage_schema_change(
        self, *, branch: str, operations: Sequence[SchemaOperation], at: Timestamp, user_id: str
    ) -> StagedSchemaChange | None:
        """Store a staged schema change with its operations and a waiting impact, and return their IDs.

        Returns none, and stores nothing, when the staged schema change that the branch holds has a running
        application of an apply.
        """
        ...


class StagingCandidateReader(Protocol):
    """Reads a branch that accepts writes and builds the candidate of submitted schema files over its schema."""

    async def read_branch(self, *, branch_name: str) -> Branch:
        """Read the branch as stored, once it accepts writes.

        Raises:
            ValidationError: When the branch does not accept writes.

        """
        ...

    async def build_candidate(
        self,
        *,
        branch: Branch,
        schemas: Sequence[SchemaRoot],
        clears: SchemaFieldClears,
        file_clears: Sequence[SchemaFieldClears],
    ) -> StagingCandidate:
        """Build the candidate of the schema files over the schema of the branch.

        `clears` is what the files state together and `file_clears` what each file states, in the order of `schemas`.

        Raises:
            SchemaNotValidError: When a `migrate` block refuses the files, or they are not a valid update of the schema
                of the branch.
            SchemaNotFoundError: When a file gives a kind of the branch schema an ID that the branch schema does not
                hold.
            SchemaOperationsRebuildError: When the operations built from the files cannot be applied, or when the
                schema they build differs from the files laid over the branch schema.

        """
        ...


class StagedImpactStore(Protocol):
    """Writes and reads the impact of the schema change that is staged on a branch."""

    async def replace_staged_impact_for_recalculation(
        self, *, branch: str, schema_change_id: str, at: Timestamp, user_id: str
    ) -> str | None:
        """Delete the staged impact of the branch and create a waiting one linked to the staged schema change.

        Returns:
            The ID of the new impact; none when the branch does not hold that staged schema change, or when an apply
            of it is running.

        """
        ...

    async def replace_staged_impact_for_apply(
        self, *, branch: str, schema_change_id: str, at: Timestamp, user_id: str
    ) -> str | None:
        """Delete the staged impact of the branch and create a waiting one, also while an apply of the change runs.

        Returns:
            The ID of the new impact; none when the branch does not hold that staged schema change.

        """
        ...

    async def get_impact(self, *, impact_id: str) -> SchemaChangeImpact | None: ...

    async def set_impact_task_id(self, *, impact_id: str, task_id: str) -> bool:
        """Store the ID of the task that calculates a running impact.

        Returns:
            Whether the impact was written; False when it is no longer running, or it or its staged schema change
            is no longer stored.

        """
        ...

    async def set_impact_stage(self, *, impact_id: str, stage: str) -> bool:
        """Store the stage of a running impact and return whether it was written."""
        ...

    async def get_schema_change_impacts(self, *, schema_change_ids: Sequence[str]) -> dict[str, SchemaChangeImpact]:
        """Return the impact of each schema change that has one, by the ID of the schema change."""
        ...

    async def complete_impact(
        self,
        *,
        impact_id: str,
        built: BuiltImpact | None,
        facts: ImpactCalculationFacts,
        invalid_operations: Sequence[StagedOperationProblem],
        schema_error: str | None,
    ) -> bool:
        """Set a running impact to done with its step and records, or with what makes the staged schema change invalid.

        Returns:
            Whether the impact was written; False when it or its staged schema change is no longer stored.

        """
        ...

    async def fail_impact(self, *, impact_id: str, error: str) -> bool:
        """Set a running impact to failed with the error, and return whether it was written."""
        ...


class ImpactRecordKindReader(Protocol):
    """Reads the kinds that the migration and validation records of impacts name."""

    async def list_impact_record_kinds(self, *, impact_ids: Sequence[str]) -> dict[str, tuple[str, ...]]:
        """Return the kinds that the records of each impact name, in alphabetical order, by the ID of the impact."""
        ...


class DataChangeChecker(Protocol):
    """Tells whether a branch changed a node of some kinds after a time."""

    async def has_changed(self, *, branch: str, kinds: Sequence[str], since: Timestamp) -> bool | None:
        """Return whether the branch changed a node with one of the kinds as a label after `since`, `None` when not known."""
        ...


class BranchStateReader(Protocol):
    """Reads a branch as the database holds it."""

    async def get_branch(self, *, name: str) -> Branch:
        """Return the branch with this name.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.

        """
        ...


class BranchRegistrySchemaReader(Protocol):
    """Reads the schema of a branch from the registry of this worker, once the registry holds the stored one."""

    async def refresh_registry(self, *, branch_name: str) -> SchemaBranch: ...


class BranchSchemaStateReader(Protocol):
    """Reads a branch and a copy of its schema as the database holds them, with the hash of the schema."""

    async def read(self, *, branch_name: str) -> BranchSchemaState:
        """Return the stored branch and its schema, with the hash of that schema.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.

        """
        ...


class BranchSchemaOwnCacheReader(Protocol):
    """Reads a branch and a copy of its schema as the database holds them, with a node cache that no other schema shares."""

    async def read_with_own_cache(self, *, branch_name: str) -> BranchSchemaState:
        """Return the stored branch and a copy of its schema with a node cache of its own, with the hash of that schema.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.

        """
        ...


class StagedOperationFitChecker(Protocol):
    """Checks whether the operations of a staged schema change still fit the schema of their branch."""

    def check(
        self,
        *,
        branch_schema: SchemaBranch,
        default_branch_schema: SchemaBranch,
        operations: Sequence[SchemaOperation],
    ) -> StagedOperationCheck:
        """Return the operations that no longer fit `branch_schema`, or the error of the schema they produce, or that schema."""
        ...


class SchemaChangeStepPlanner(Protocol):
    """Plans the steps that apply schema changes to a schema; it changes no schema that it receives."""

    def plan_direction(
        self,
        *,
        direction: SchemaChangeStepDirection,
        saves_schema: bool,
        base_schema: SchemaBranch,
        target_schema: SchemaBranch,
        target_changes: Sequence[StoredSchemaChange],
        changes: Sequence[StoredSchemaChange],
        resolutions: SchemaConflictResolutions,
    ) -> tuple[PlannedStep, ...]:
        """Return one step for each schema change of `changes`, in their order; both lists are in the order in which their side applied them."""
        ...


class StepValidator(Protocol):
    """Validates the constraints of a schema validation on the nodes of a branch; it stores nothing."""

    async def run(
        self,
        *,
        branch: Branch,
        schema: SchemaBranch,
        validation: SchemaUpdateValidationResult,
        skip: frozenset[SchemaPath],
        is_isolated: bool,
    ) -> list[ValidationOutcome]:
        """Return the outcome of each constraint of `validation` whose path is not in `skip`.

        Args:
            schema: The schema that the constraints are checked against.
            is_isolated: Whether to read the default branch as it was when the branch was created or last rebased.

        """
        ...


class MigrationCounter(Protocol):
    """Counts what the migrations of a schema update would change on a branch, without a write."""

    async def count(
        self,
        *,
        branch: Branch,
        previous_schema: SchemaBranch,
        new_schema: SchemaBranch,
        migrations: Sequence[SchemaUpdateMigrationInfo],
        at: Timestamp,
        scopes: Sequence[frozenset[str] | None] | None = None,
    ) -> list[tuple[MigrationKindCount, ...]]:
        """Return, for each migration in the order given, one entry for each kind that has a node it would change.

        Args:
            previous_schema: The schema of the branch before the update.
            new_schema: The schema of the branch after the update.
            scopes: Node IDs in migration order. A missing scope counts every node, an empty scope counts none.
            at: The time at which the nodes are read.

        """
        ...


class BranchWriteChecker(Protocol):
    """Checks whether a branch accepts a change."""

    async def check(self, branch: Branch) -> None:
        """Accept the branch, or refuse it.

        Raises:
            BranchStatusError: When the status of the branch, or a merge, refuses the change.

        """
        ...


class ApplyStateReader(Protocol):
    """Tells whether the apply of the staged schema change of a branch runs, or stopped with its worker."""

    async def read(
        self, *, branch: str, operation_started_at: Timestamp | None, now: Timestamp
    ) -> StagedApplyState: ...


class ImpactCalculator(Protocol):
    """Calculates a running impact of the schema change staged on a branch, and stores the result."""

    async def calculate(self, *, branch_name: str, impact_id: str, task_id: str) -> StagedImpactOutcome:
        """Return what the calculation found, with the error of a calculation that failed."""
        ...


class StagedApplyStore(Protocol):
    """Writes the records of an apply of a staged schema change, an application with one step, and moves them through their statuses."""

    async def start_staged_apply(
        self,
        *,
        schema_change_id: str,
        branch: str,
        at: Timestamp,
        branch_schema_changed_at: Timestamp | None,
        user_id: str,
    ) -> StartedApply | None:
        """Create the running application of the apply at `at`, with its one running step; the schema change stays staged.

        Returns:
            The IDs of the records; none, and nothing created, when the schema change is not staged on the branch or an
            application of an apply of it is running.

        """
        ...

    async def set_staged_apply_update_at(self, *, application_id: str, at: Timestamp) -> bool:
        """Set the timestamp of the step of the apply to `at`, the timestamp of the graph writes of its update.

        Returns false, and writes nothing, when the application is no longer the running application of the apply.
        """
        ...

    async def mark_staged_applied(
        self, *, application_id: str, version: int, parent_id: str | None, applied_at: Timestamp, user_id: str
    ) -> bool:
        """Set the schema change, the step and the application to applied with the version, and delete the impact.

        Returns false when the application is no longer the running application of the apply, or the parent is no
        longer stored.
        """
        ...

    async def mark_staged_refused(self, *, application_id: str, text: str, user_id: str) -> bool:
        """Set the application to refused with the text, and return false when it is no longer running."""
        ...

    async def mark_staged_failed(self, *, application_id: str, error: str, user_id: str) -> bool:
        """Set the application and its step to failed with the error, close its migration records, and return false when it is no longer running."""
        ...


class SchemaUpdateAnnouncer(Protocol):
    """Tells this worker and the listeners of events that the schema of a branch was updated."""

    async def notify(self, *, branch: Branch, diff: SchemaDiff, meta: EventMeta) -> None: ...


class StagedApplyAnnouncer(Protocol):
    """Tells this worker and the listeners of events that the schema change staged on a branch was applied."""

    async def announce_applied(
        self, *, branch: Branch, schema_change_id: str, version: int, diff: SchemaDiff, context: InfrahubContext
    ) -> None:
        """Announce the apply of a staged schema change, after the update of the branch succeeded.

        Args:
            branch: The branch after the update, which holds its new schema hash.
            version: The version that the schema change got in the history of the branch.

        """
        ...


class StagedSchemaChangeDiscardStore(Protocol):
    """Deletes the schema change staged on a branch."""

    async def discard_staged_schema_change(self, *, branch: str, schema_change_id: str) -> bool:
        """Delete a schema change when it is the one staged on a branch, and return whether it was deleted.

        Nothing is deleted when the branch stages another schema change or none, or when an apply of it is running.
        """
        ...
