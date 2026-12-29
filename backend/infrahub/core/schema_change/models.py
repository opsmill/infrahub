from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import TYPE_CHECKING, assert_never

from infrahub.core.schema_change.enums import (
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
    SchemaChangeMigrationStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
)
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from pydantic import JsonValue

    from infrahub.core.constants import SchemaOperationCause, SchemaPathType
    from infrahub.core.migrations.query.selection import MigrationKindCount
    from infrahub.core.models import SchemaItemCause
    from infrahub.core.schema_change.enums import (
        SchemaChangeApplicationStatus,
        SchemaChangeApplicationType,
        SchemaChangeInvalidOperationReason,
        SchemaChangeLeftOutReason,
        SchemaChangeMigrationCountUnknownReason,
        SchemaChangeSource,
        SchemaChangeStatus,
        SchemaChangeValidationResult,
        SchemaOperationNodeType,
        SchemaOperationSection,
        SchemaOperationType,
    )
    from infrahub.core.schema_change.operations import SchemaOperation


@dataclass(frozen=True)
class SchemaChange:
    """One change to the schema of a branch, made of one or more operations."""

    uuid: str
    branch: str
    """The branch whose schema it changed. It is not stored on a schema change that an application owns, and is then read from the application."""

    status: SchemaChangeStatus
    source: SchemaChangeSource
    summary: str
    format_version: int
    created_at: str
    created_by: str
    updated_at: str
    updated_by: str
    version: int | None = None
    """Set when the status becomes applied; unique among the applied schema changes of the branch.

    A schema change that an application owns has none.
    """

    applied_at: str | None = None
    """The timestamp of the graph writes of the application that applied it."""


@dataclass(frozen=True)
class SchemaChangeOperation:
    """One stored operation of a schema change; the operations apply in the order of `position`."""

    uuid: str
    position: int
    operation_type: SchemaOperationType
    kind: str
    created_at: str
    created_by: str
    node_type: SchemaOperationNodeType | None = None
    section: SchemaOperationSection | None = None
    element_name: str | None = None
    property_name: str | None = None
    value: str | None = None
    """JSON text, or `None` when the operation sets no value, so that the JSON value `null` is apart from no value."""

    previous_value: str | None = None
    """JSON text, or `None` when the operation has no previous value, so that the JSON value `null` is apart from none."""


@dataclass(frozen=True)
class SchemaChangeApplication:
    """One load, merge, rebase or apply of a staged schema change that applied one or more schema changes to a branch."""

    uuid: str
    target_branch: str
    """The branch that the schema changes were applied to, which is the default branch for a merge."""

    application_type: SchemaChangeApplicationType
    status: SchemaChangeApplicationStatus
    at: str
    """The timestamp of the graph writes of the one step of a load, or the timestamp of a merge."""

    created_at: str
    created_by: str
    updated_at: str
    updated_by: str
    source_branch: str | None = None
    """The branch that was merged, or the default branch for a rebase; not set for a load or an apply."""

    branched_from: str | None = None
    """The `branched_from` that the branch had before a rebase; set for a rebase only."""

    error: str | None = None
    branch_schema_changed_at: str | None = None
    """The time the schema of the branch last changed before the apply of a staged schema change; set for such an apply only."""


@dataclass(frozen=True)
class StoredLeftOutOperation:
    """One operation of a schema change that a step did not apply, with its position in that schema change."""

    position: int
    operation: SchemaOperation
    reason: SchemaChangeLeftOutReason


@dataclass(frozen=True)
class SchemaChangeStep:
    """One schema change inside an application or an impact, identified inside its parent by `position`."""

    uuid: str
    position: int
    direction: SchemaChangeStepDirection
    status: SchemaChangeStepStatus
    summary: str
    """The summary of the schema change, kept so that a step whose schema change is deleted still has a name."""

    source_schema_change_id: str
    """The ID of the schema change whose operations the step read."""

    left_out_operations: tuple[StoredLeftOutOperation, ...]
    """One entry for each operation of the schema change that the step did not apply."""

    created_at: str
    updated_at: str
    at: str | None = None
    """The timestamp of every graph write of the step, set when the step starts; never set in an impact."""

    error: str | None = None
    target_version: int | None = None
    """The version the schema change would receive on the default branch if the merge succeeded."""

    def __post_init__(self) -> None:
        if self.target_version is not None and (
            self.direction is not SchemaChangeStepDirection.BRANCH_ON_DEFAULT
            or self.status not in {SchemaChangeStepStatus.PASSES, SchemaChangeStepStatus.WOULD_FAIL}
        ):
            raise ValueError("Only a checked branch_on_default step can hold a target version")


@dataclass(frozen=True)
class SchemaChangeMigration:
    """One migration that a step ran, or would run for a planned record, identified inside its step by `position`."""

    uuid: str
    position: int
    migration_name: str
    path_type: SchemaPathType
    schema_kind: str
    status: SchemaChangeMigrationStatus
    created_at: str
    updated_at: str
    field_name: str | None = None
    property_name: str | None = None
    nbr_migrations_executed: int | None = None
    errors: tuple[str, ...] = ()
    kind_counts: tuple[MigrationKindCount, ...] = ()
    """What the migration would change on each kind, ordered by kind; empty for a record that is not planned."""

    kind_counts_unknown_reason: SchemaChangeMigrationCountUnknownReason | None = None
    """Why a planned migration was not counted; `kind_counts` is then empty. Null for a record that is not planned."""

    def __post_init__(self) -> None:
        """Refuse the counts by kind out of order, and the count fields that no write of the status produces.

        Raises:
            ValueError: When the counts are not ordered by kind with each kind once, when a record that is not planned
                holds counts or a reason, or when a record holds both.

        """
        if any(previous.kind >= entry.kind for previous, entry in itertools.pairwise(self.kind_counts)):
            raise ValueError("The counts by kind of a SchemaChangeMigration are not ordered by kind")
        if self.status is not SchemaChangeMigrationStatus.PLANNED:
            if self.kind_counts:
                raise ValueError(
                    f"A SchemaChangeMigration with the status '{self.status.value}' holds counts by kind; only a "
                    "planned migration holds them"
                )
            if self.kind_counts_unknown_reason is not None:
                raise ValueError(
                    f"A SchemaChangeMigration with the status '{self.status.value}' holds a reason why it was not "
                    "counted; only a planned migration holds one"
                )
        if self.kind_counts_unknown_reason is not None and self.kind_counts:
            raise ValueError("A SchemaChangeMigration holds both counts by kind and a reason why it was not counted")


@dataclass(frozen=True)
class SchemaChangeValidation:
    """One constraint validated on one schema path, identified inside its step or its application by `position`."""

    uuid: str
    position: int
    constraint_name: str
    path_type: SchemaPathType
    schema_kind: str
    result: SchemaChangeValidationResult
    failing_nodes_total: int
    """The number of distinct failing nodes, which can be higher than the number of stored IDs."""

    failing_node_ids: tuple[str, ...]
    failing_node_details: tuple[str, ...]
    """What the validation reported for the node at the same index of `failing_node_ids`; an empty text for none."""

    created_at: str
    field_name: str | None = None
    property_name: str | None = None
    error: str | None = None
    """Set when the validation could not run."""


@dataclass(frozen=True)
class SchemaChangeValidationSummary:
    """A validation record without its failing nodes, as a page of validation records returns it."""

    uuid: str
    position: int
    constraint_name: str
    path_type: SchemaPathType
    schema_kind: str
    result: SchemaChangeValidationResult
    failing_nodes_total: int
    """The number of distinct failing nodes, which can be higher than the number of stored IDs."""

    created_at: str
    field_name: str | None = None
    property_name: str | None = None
    error: str | None = None
    """Set when the validation could not run."""


@dataclass(frozen=True)
class StagedOperationProblem:
    """One operation of a staged schema change that no longer fits the schema of its branch."""

    position: int
    """The stored position of the operation in its schema change."""

    reason: SchemaChangeInvalidOperationReason
    current_value: JsonValue
    """What the branch holds now, by reason.

    `None` for `element_removed`; for `value_changed`, the value of the property, or the name and the namespace of the
    node for a rename of a node; for `element_exists`, the definition of the element.
    """


@dataclass(frozen=True)
class SchemaChangeImpact:
    """What one or more schema changes would run on a branch, calculated without applying them."""

    uuid: str
    impact_type: SchemaChangeImpactType
    branch: str
    status: SchemaChangeImpactStatus
    calculated_at: str
    """The time the calculation was requested while it runs, then the time it started reading."""

    calculated_by: str
    resolutions_hash: str
    """A hash of the resolutions of the conflicts on schema vertices at the calculation."""

    refusals: tuple[str, ...]
    """The refusals that belong to no step; the impact is refused when it holds one."""

    branched_from: str | None = None
    """The `branched_from` of the branch at the calculation; set only when the calculation is done."""

    branch_version: int | None = None
    """The highest applied version of the branch at the calculation."""

    default_branch_version: int | None = None
    """The highest applied version of the default branch at the calculation."""

    error: str | None = None
    """Set only when the calculation failed."""

    task_id: str | None = None
    """The ID of the task that calculates the impact."""

    schema_hash: str | None = None
    """The hash of the schema of the branch at the calculation; set only when the calculation is done."""

    invalid_operations: tuple[StagedOperationProblem, ...] = ()
    """One entry for each operation that no longer fits the schema of the branch."""

    schema_error: str | None = None
    """The error of a schema that the operations produce but that is not valid; set only when every operation fits."""

    stage: str | None = None
    default_branch_schema_hash: str | None = None
    staged_schema_change_id: str | None = None
    """The schema change staged on the branch when the merge checks ran."""

    def __post_init__(self) -> None:
        if self.stage is not None and self.status is not SchemaChangeImpactStatus.RUNNING:
            raise ValueError("Only a running impact can have a stage")
        if self.impact_type is SchemaChangeImpactType.BEFORE_MERGE:
            if self.invalid_operations or self.schema_error is not None:
                raise ValueError("A before-merge impact holds no invalid operations or schema error")
            if self.status is SchemaChangeImpactStatus.DONE and self.default_branch_schema_hash is None:
                raise ValueError("A done before-merge impact requires the default branch schema hash")
        holds_calculation = (
            self.branched_from is not None
            or self.schema_hash is not None
            or self.default_branch_schema_hash is not None
            or self.branch_version is not None
            or self.default_branch_version is not None
            or self.staged_schema_change_id is not None
            or bool(self.invalid_operations)
            or self.schema_error is not None
        )
        match self.status:
            case SchemaChangeImpactStatus.WAITING | SchemaChangeImpactStatus.RUNNING:
                if holds_calculation or self.error is not None:
                    raise ValueError(
                        f"A {self.status.value} impact holds no branched_from, schema hash, default branch schema hash, "
                        "branch version, default branch version, staged schema change ID, "
                        "invalid operations, schema error or error"
                    )
            case SchemaChangeImpactStatus.DONE:
                if self.branched_from is None or self.schema_hash is None:
                    raise ValueError("A done impact holds a branched_from and a schema hash")
                if self.error is not None:
                    raise ValueError("A done impact holds no error")
            case SchemaChangeImpactStatus.FAILED:
                if self.error is None:
                    raise ValueError("A failed impact holds an error")
                if holds_calculation:
                    raise ValueError(
                        "A failed impact holds no branched_from, schema hash, default branch schema hash, "
                        "branch version, default branch version, staged schema change ID, "
                        "invalid operations or schema error"
                    )
            case _:
                assert_never(self.status)
        if self.schema_error is not None and self.invalid_operations:
            raise ValueError("An impact holds no schema error together with invalid operations")

    def is_out_of_date(self, *, schema_hash: str | None, branched_from: str) -> bool | None:
        """Return whether the schema hash or the `branched_from` of the branch differs from what the calculation read.

        Args:
            schema_hash: The hash of the schema of the branch now.
            branched_from: The `branched_from` of the branch now.

        Returns:
            None for an impact whose calculation runs or failed, which read neither.

        """
        if self.status is not SchemaChangeImpactStatus.DONE or self.branched_from is None:
            return None
        return schema_hash != self.schema_hash or Timestamp(branched_from) != Timestamp(self.branched_from)

    def before_merge_inputs_changed(
        self,
        *,
        schema_hash: str | None,
        default_branch_schema_hash: str | None,
        branched_from: str,
        staged_schema_change_id: str | None,
        branch_version: int | None,
        default_branch_version: int | None,
    ) -> bool | None:
        """Compare branch state before reading conflict selections for a completed pre-merge result."""
        branch_changed = self.is_out_of_date(schema_hash=schema_hash, branched_from=branched_from)
        if branch_changed is None:
            return None
        return (
            branch_changed
            or default_branch_schema_hash != self.default_branch_schema_hash
            or staged_schema_change_id != self.staged_schema_change_id
            or branch_version != self.branch_version
            or default_branch_version != self.default_branch_version
        )


@dataclass(frozen=True)
class CausedMigration:
    """A migration record with the operations that caused it, as a page of records returns it."""

    migration: SchemaChangeMigration
    causes: tuple[SchemaItemCause, ...]
    """In the order of the position of the operation; empty when no operation caused the record."""


@dataclass(frozen=True)
class CausedValidation:
    """A validation record without its failing nodes, with the operations that caused it, as a page returns it."""

    validation: SchemaChangeValidationSummary
    causes: tuple[SchemaItemCause, ...]
    """In the order of the position of the operation; empty when no operation caused the record."""


@dataclass(frozen=True)
class SchemaOperationMigrationLink:
    """One migration record that an operation caused, with whether the operation stated or derived its value."""

    cause: SchemaOperationCause
    migration: SchemaChangeMigration
    causes: tuple[SchemaItemCause, ...]
    """Every operation that caused the migration record, this one included, in the order of their position."""
