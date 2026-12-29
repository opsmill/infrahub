from infrahub.utils import InfrahubStringEnum


class SchemaChangeStatus(InfrahubStringEnum):
    STAGED = "staged"
    RUNNING = "running"
    APPLIED = "applied"
    FAILED = "failed"


class SchemaChangeSource(InfrahubStringEnum):
    USER = "user"
    CORE_SCHEMA_UPDATE = "core_schema_update"
    UPGRADE = "upgrade"


class SchemaChangeApplicationType(InfrahubStringEnum):
    LOAD = "load"
    MERGE = "merge"
    REBASE = "rebase"
    APPLY = "apply"


class SchemaChangeApplicationStatus(InfrahubStringEnum):
    RUNNING = "running"
    APPLIED = "applied"
    REFUSED = "refused"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


class SchemaChangeStepDirection(InfrahubStringEnum):
    DIRECT = "direct"
    BRANCH_ON_DEFAULT = "branch_on_default"
    DEFAULT_ON_BRANCH = "default_on_branch"


class SchemaChangeStepStatus(InfrahubStringEnum):
    """The statuses of a step of an application, then those of a step of an impact; both use `skipped`."""

    WAITING = "waiting"
    RUNNING = "running"
    APPLIED = "applied"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"
    SKIPPED = "skipped"
    NOT_REACHED = "not_reached"
    PASSES = "passes"
    WOULD_FAIL = "would_fail"
    CONFLICT = "conflict"
    NOT_CHECKED = "not_checked"


APPLICATION_STEP_STATUSES = (
    SchemaChangeStepStatus.WAITING,
    SchemaChangeStepStatus.RUNNING,
    SchemaChangeStepStatus.APPLIED,
    SchemaChangeStepStatus.FAILED,
    SchemaChangeStepStatus.ROLLED_BACK,
    SchemaChangeStepStatus.SKIPPED,
    SchemaChangeStepStatus.NOT_REACHED,
)
"""The statuses that a step of an application can have."""

STAGED_IMPACT_STEP_STATUSES = (SchemaChangeStepStatus.PASSES, SchemaChangeStepStatus.WOULD_FAIL)
"""The statuses that the step of the impact of a staged schema change can have."""

BEFORE_MERGE_IMPACT_STEP_STATUSES = (SchemaChangeStepStatus.CONFLICT, SchemaChangeStepStatus.NOT_CHECKED)
"""The statuses that only a step of a before-merge result can have, besides those of a staged impact."""


class SchemaChangeLeftOutReason(InfrahubStringEnum):
    ALREADY_REMOVED_ON_DEFAULT_BRANCH = "already_removed_on_default_branch"
    ALREADY_REMOVED_ON_BRANCH = "already_removed_on_branch"
    REMOVED_ON_DEFAULT_BRANCH = "removed_on_default_branch"
    REMOVED_ON_BRANCH = "removed_on_branch"
    ALREADY_EXISTS_ON_DEFAULT_BRANCH = "already_exists_on_default_branch"
    ALREADY_EXISTS_ON_BRANCH = "already_exists_on_branch"
    ADDED_AND_REMOVED_ON_BRANCH = "added_and_removed_on_branch"
    ADDED_AND_REMOVED_ON_DEFAULT_BRANCH = "added_and_removed_on_default_branch"
    INCLUDED_IN_ADDITION = "included_in_addition"
    CONFLICT_RESOLVED_FOR_DEFAULT_BRANCH = "conflict_resolved_for_default_branch"
    CONFLICT_RESOLVED_FOR_BRANCH = "conflict_resolved_for_branch"


class SchemaChangeValidationResult(InfrahubStringEnum):
    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"


class SchemaChangeImpactType(InfrahubStringEnum):
    BEFORE_MERGE = "before_merge"
    STAGED = "staged"


class SchemaChangeImpactStatus(InfrahubStringEnum):
    WAITING = "waiting"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class SchemaChangeInvalidOperationReason(InfrahubStringEnum):
    ELEMENT_REMOVED = "element_removed"
    VALUE_CHANGED = "value_changed"
    ELEMENT_EXISTS = "element_exists"


class SchemaChangeMigrationCountUnknownReason(InfrahubStringEnum):
    """Why the impact does not count what a planned migration would change."""

    KIND_RENAMED = "kind_renamed"
    ATTRIBUTE_RENAMED = "attribute_renamed"
    ATTRIBUTE_ADDED_OR_REMOVED = "attribute_added_or_removed"
    INHERITANCE_CHANGED = "inheritance_changed"
    KIND_REMOVED = "kind_removed"


class SchemaChangeMigrationStatus(InfrahubStringEnum):
    PLANNED = "planned"
    WAITING = "waiting"
    RUNNING = "running"
    APPLIED = "applied"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"
    CANCELLED = "cancelled"


class SchemaOperationType(InfrahubStringEnum):
    NODE_ADD = "node_add"
    NODE_REMOVE = "node_remove"
    NODE_PROPERTY = "node_property"
    NODE_RENAME = "node_rename"
    ELEMENT_ADD = "element_add"
    ELEMENT_REMOVE = "element_remove"
    ELEMENT_PROPERTY = "element_property"


class SchemaOperationNodeType(InfrahubStringEnum):
    NODE = "node"
    GENERIC = "generic"


class SchemaOperationSection(InfrahubStringEnum):
    ATTRIBUTES = "attributes"
    RELATIONSHIPS = "relationships"


class SchemaChangeRecordLabel(InfrahubStringEnum):
    SCHEMA_CHANGE = "SchemaChange"
    OPERATION = "SchemaChangeOperation"
    APPLICATION = "SchemaChangeApplication"
    STEP = "SchemaChangeStep"
    MIGRATION = "SchemaChangeMigration"
    VALIDATION = "SchemaChangeValidation"
    IMPACT = "SchemaChangeImpact"


class SchemaChangeEdgeType(InfrahubStringEnum):
    """Kept out of the graph's edge types because the branch data deletion iterates over that set."""

    SCHEMA_CHANGE_HAS_OPERATION = "SCHEMA_CHANGE_HAS_OPERATION"
    SCHEMA_CHANGE_HAS_PARENT = "SCHEMA_CHANGE_HAS_PARENT"
    SCHEMA_CHANGE_HAS_STEP = "SCHEMA_CHANGE_HAS_STEP"
    SCHEMA_APPLICATION_HAS_STEP = "SCHEMA_APPLICATION_HAS_STEP"
    SCHEMA_IMPACT_HAS_STEP = "SCHEMA_IMPACT_HAS_STEP"
    SCHEMA_IMPACT_HAS_VALIDATION = "SCHEMA_IMPACT_HAS_VALIDATION"
    """A validation of the data diff belongs to the impact directly and has no operation as a cause."""

    SCHEMA_IMPACT_HAS_SCHEMA_CHANGE = "SCHEMA_IMPACT_HAS_SCHEMA_CHANGE"
    """From the impact of a staged schema change to that schema change."""

    SCHEMA_STEP_HAS_MIGRATION = "SCHEMA_STEP_HAS_MIGRATION"
    SCHEMA_STEP_HAS_VALIDATION = "SCHEMA_STEP_HAS_VALIDATION"
    SCHEMA_APPLICATION_HAS_SCHEMA_CHANGE = "SCHEMA_APPLICATION_HAS_SCHEMA_CHANGE"
    """From an application to a schema change that it owns, which has no `branch` property and is deleted with it."""

    SCHEMA_APPLICATION_HAS_VALIDATION = "SCHEMA_APPLICATION_HAS_VALIDATION"
    """From an application to a validation record that belongs to no single step of it."""

    SCHEMA_OPERATION_CAUSED_MIGRATION = "SCHEMA_OPERATION_CAUSED_MIGRATION"
    """From an operation to a migration record of a step of its schema change; its `cause` property is `stated` or `derived`."""

    SCHEMA_OPERATION_CAUSED_VALIDATION = "SCHEMA_OPERATION_CAUSED_VALIDATION"
    """From an operation to a validation record of a step of its schema change; its `cause` property is `stated` or `derived`."""
