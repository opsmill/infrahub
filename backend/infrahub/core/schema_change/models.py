from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrahub.core.constants import SchemaOperationCause, SchemaPathType
    from infrahub.core.schema_change.enums import (
        SchemaChangeApplicationStatus,
        SchemaChangeApplicationType,
        SchemaChangeImpactType,
        SchemaChangeLeftOutReason,
        SchemaChangeMigrationStatus,
        SchemaChangeSource,
        SchemaChangeStatus,
        SchemaChangeStepDirection,
        SchemaChangeStepStatus,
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
    status: SchemaChangeStatus
    source: SchemaChangeSource
    summary: str
    format_version: int
    created_at: str
    created_by: str
    updated_at: str
    updated_by: str
    version: int | None = None
    """Set when the status becomes applied; unique among the applied schema changes of the branch."""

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
    """One load, merge or rebase that applied one or more schema changes to a branch."""

    uuid: str
    branch: str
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
    """The branch that was merged; set for a merge only."""

    branched_from: str | None = None
    """The `branched_from` that the branch had before a rebase; set for a rebase only."""

    error: str | None = None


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
class SchemaChangeImpact:
    """What one or more schema changes would run on a branch, calculated without applying them."""

    uuid: str
    impact_type: SchemaChangeImpactType
    branch: str
    calculated_at: str
    calculated_by: str
    branched_from: str
    """The `branched_from` of the branch at the calculation."""

    resolutions_hash: str
    """A hash of the resolutions of the conflicts on schema vertices at the calculation."""

    refusals: tuple[str, ...]
    """The refusals that belong to no step; the impact is refused when it holds one."""

    branch_version: int | None = None
    """The highest applied version of the branch at the calculation."""

    default_branch_version: int | None = None
    """The highest applied version of the default branch at the calculation."""


@dataclass(frozen=True)
class SchemaOperationMigrationLink:
    """One migration record that an operation caused, with whether the operation stated or derived its value."""

    cause: SchemaOperationCause
    migration: SchemaChangeMigration
