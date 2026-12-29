from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from graphene import ID, Boolean, DateTime, Enum, Field, Int, List, NonNull, ObjectType, String
from graphene.types.generic import GenericScalar

from infrahub.core.constants import SchemaOperationCause as SchemaOperationCauseEnum
from infrahub.core.constants import SchemaPathType as SchemaPathTypeEnum
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_FAILING_NODES_DEFAULT_LIMIT,
    SCHEMA_CHANGE_FAILING_NODES_MAX_LIMIT,
    SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_OPERATIONS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS,
    SCHEMA_CHANGE_STEPS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_STEPS_MAX_LIMIT,
    SCHEMA_CHANGE_VALIDATIONS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT,
)
from infrahub.core.schema_change.enums import (
    APPLICATION_STEP_STATUSES,
    BEFORE_MERGE_IMPACT_STEP_STATUSES,
    STAGED_IMPACT_STEP_STATUSES,
)
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus as SchemaChangeApplicationStatusEnum
from infrahub.core.schema_change.enums import SchemaChangeApplicationType as SchemaChangeApplicationTypeEnum
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus as SchemaChangeImpactStatusEnum
from infrahub.core.schema_change.enums import SchemaChangeImpactType as SchemaChangeImpactTypeEnum
from infrahub.core.schema_change.enums import (
    SchemaChangeInvalidOperationReason as SchemaChangeInvalidOperationReasonEnum,
)
from infrahub.core.schema_change.enums import SchemaChangeLeftOutReason as SchemaChangeLeftOutReasonEnum
from infrahub.core.schema_change.enums import (
    SchemaChangeMigrationCountUnknownReason as SchemaChangeMigrationCountUnknownReasonEnum,
)
from infrahub.core.schema_change.enums import SchemaChangeMigrationStatus as SchemaChangeMigrationStatusEnum
from infrahub.core.schema_change.enums import SchemaChangeSource as SchemaChangeSourceEnum
from infrahub.core.schema_change.enums import SchemaChangeStatus as SchemaChangeStatusEnum
from infrahub.core.schema_change.enums import SchemaChangeStepDirection as SchemaChangeStepDirectionEnum
from infrahub.core.schema_change.enums import SchemaChangeStepStatus as SchemaChangeStepStatusEnum
from infrahub.core.schema_change.enums import SchemaChangeValidationResult as SchemaChangeValidationResultEnum
from infrahub.core.schema_change.enums import SchemaOperationNodeType as SchemaOperationNodeTypeEnum
from infrahub.core.schema_change.enums import SchemaOperationSection as SchemaOperationSectionEnum
from infrahub.core.schema_change.enums import SchemaOperationType as SchemaOperationTypeEnum
from infrahub.graphql.resolvers.schema_change import (
    schema_change_application_steps_resolver,
    schema_change_expected_version_resolver,
    schema_change_final_validations_resolver,
    schema_change_impact_data_changed_resolver,
    schema_change_impact_data_validations_resolver,
    schema_change_impact_merge_application_resolver,
    schema_change_impact_out_of_date_resolver,
    schema_change_impact_resolver,
    schema_change_impact_steps_resolver,
    schema_change_migrations_resolver,
    schema_change_operation_migrations_resolver,
    schema_change_operations_resolver,
    schema_change_step_left_out_operations_resolver,
    schema_change_step_schema_change_resolver,
    schema_change_step_target_version_resolver,
    schema_change_step_validations_resolver,
    schema_change_steps_resolver,
    schema_change_validation_failing_nodes_resolver,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from enum import Enum as PyEnum

    from infrahub.utils import InfrahubStringEnum

_STAGED_IMPACT_LOCK_TTL_MINUTES = timedelta(seconds=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS) // timedelta(
    minutes=1
)


def _describe_values[EnumT: InfrahubStringEnum](
    description: str, values: Mapping[EnumT, str]
) -> Callable[[EnumT | None], str | None]:
    """Return the description of an enumeration and of those of its values that have one."""

    def describe(value: EnumT | None) -> str | None:
        if value is None:
            return description
        return values.get(value)

    return describe


# Keep each description a single line: graphql-core's SDL printer dedents multi-line descriptions
# differently across versions, which makes the generated schema.graphql environment-dependent.
SchemaChangeStatus = Enum.from_enum(
    SchemaChangeStatusEnum,
    description="Status of a schema change of a branch.",
)

SchemaChangeSource = Enum.from_enum(
    SchemaChangeSourceEnum,
    description=_describe_values(
        description=(
            "What made a schema change: a user's schema load or dropdown or enum change, the core schema update of "
            "an upgrade, or the rebase of a branch that was open at an upgrade."
        ),
        values={
            SchemaChangeSourceEnum.UPGRADE: (
                "The schema change that the rebase after an upgrade created for a branch that was open at the upgrade."
            )
        },
    ),
)

SchemaChangeApplicationType = Enum.from_enum(
    SchemaChangeApplicationTypeEnum,
    description=_describe_values(
        description="What produced an application.",
        values={
            SchemaChangeApplicationTypeEnum.LOAD: (
                "A schema load, a dropdown or enum mutation, or the core schema update."
            ),
            SchemaChangeApplicationTypeEnum.REBASE: (
                "A rebase of a branch. Its steps apply the schema changes that the default branch got after the "
                "branch was created or last rebased, then the branch's own schema changes."
            ),
            SchemaChangeApplicationTypeEnum.APPLY: "An apply of a staged schema change.",
        },
    ),
)

SchemaChangeApplicationStatus = Enum.from_enum(
    SchemaChangeApplicationStatusEnum,
    description=_describe_values(
        description="Status of one load, merge or rebase that applied schema changes to a branch.",
        values={
            SchemaChangeApplicationStatusEnum.REFUSED: (
                "A merge that was refused before any write to the default branch, or a rebase that was refused before "
                "any write to the branch."
            ),
            SchemaChangeApplicationStatusEnum.FAILED: (
                "A load that failed, or a merge or a rebase that stopped and is not rolled back yet."
            ),
            SchemaChangeApplicationStatusEnum.ROLLED_BACK: (
                "A merge or a rebase that failed and whose writes were rolled back."
            ),
        },
    ),
)

SchemaChangeStepDirection = Enum.from_enum(
    SchemaChangeStepDirectionEnum,
    description=_describe_values(
        description="Which schema change a step applies, and on which nodes its migrations run.",
        values={
            SchemaChangeStepDirectionEnum.DIRECT: (
                "The schema change is applied to the branch it is stored on, as the one step of a load is."
            ),
            SchemaChangeStepDirectionEnum.BRANCH_ON_DEFAULT: (
                "A schema change of the branch, run on the default branch's nodes."
            ),
            SchemaChangeStepDirectionEnum.DEFAULT_ON_BRANCH: (
                "A schema change of the default branch, run on the nodes that came from the branch."
            ),
        },
    ),
)

_STEP_STATUS_DESCRIPTIONS = {
    SchemaChangeStepStatusEnum.ROLLED_BACK.name: (
        "The step was applied, and a later step of the same merge or rebase failed."
    ),
    SchemaChangeStepStatusEnum.SKIPPED.name: "Every operation of the step was left out.",
    SchemaChangeStepStatusEnum.NOT_REACHED.name: (
        "The merge or the rebase was refused, or failed before this step started."
    ),
    SchemaChangeStepStatusEnum.PASSES.name: "A step of an impact whose validations all passed.",
    SchemaChangeStepStatusEnum.WOULD_FAIL.name: "A step of an impact with a validation that failed or could not run.",
    SchemaChangeStepStatusEnum.CONFLICT.name: (
        "A step of a before-merge result that the merge would refuse. `error` holds the reason."
    ),
    SchemaChangeStepStatusEnum.NOT_CHECKED.name: "A step of a before-merge result after a step that the merge would refuse.",
}


def _describe_step_status(value: PyEnum | None) -> str | None:
    if value is None:
        return "Status of a step of an application or of an impact."
    return _STEP_STATUS_DESCRIPTIONS.get(value.name)


SchemaChangeStepStatus = Enum(
    "SchemaChangeStepStatus",
    [
        (status.name, status.value)
        for status in (*APPLICATION_STEP_STATUSES, *STAGED_IMPACT_STEP_STATUSES, *BEFORE_MERGE_IMPACT_STEP_STATUSES)
    ],
    description=_describe_step_status,
)

SchemaChangeLeftOutReason = Enum.from_enum(
    SchemaChangeLeftOutReasonEnum,
    description=_describe_values(
        description="Why a step did not apply an operation of its schema change.",
        values={
            SchemaChangeLeftOutReasonEnum.ADDED_AND_REMOVED_ON_BRANCH: (
                "The branch adds the element and removes it in a later schema change."
            ),
            SchemaChangeLeftOutReasonEnum.ADDED_AND_REMOVED_ON_DEFAULT_BRANCH: (
                "The default branch adds the element and removes it in a later schema change."
            ),
            SchemaChangeLeftOutReasonEnum.INCLUDED_IN_ADDITION: (
                "The same side added the element with a name that the other side has, then renamed it; the addition "
                "is applied with the last name."
            ),
        },
    ),
)

SchemaChangeImpactType = Enum.from_enum(
    SchemaChangeImpactTypeEnum,
    description=_describe_values(
        description="What an impact describes.",
        values={
            SchemaChangeImpactTypeEnum.BEFORE_MERGE: (
                "What a merge of the branch would run on the default branch. Returned by InfrahubSchemaChangeBeforeMergeResult."
            ),
            SchemaChangeImpactTypeEnum.STAGED: (
                "The impact of the staged schema change of a branch on that branch's data."
            ),
        },
    ),
)

SchemaChangeImpactStatus = Enum.from_enum(
    SchemaChangeImpactStatusEnum,
    description=(
        "Whether the calculation is waiting, running, completed or failed. A calculation is WAITING from its "
        "request until a worker starts it. An interrupted staged impact can remain RUNNING. "
        "A before-merge calculation that stopped returns FAILED."
    ),
)

SchemaChangeInvalidOperationReason = Enum.from_enum(
    SchemaChangeInvalidOperationReasonEnum,
    description=_describe_values(
        description="Why an operation of a staged schema change no longer fits the branch's current schema.",
        values={
            SchemaChangeInvalidOperationReasonEnum.ELEMENT_REMOVED: (
                "The branch's current schema no longer has the kind, attribute or relationship that the operation "
                "changes, or the property that the operation sets, for example a parameter of the previous kind of "
                "an attribute whose kind the branch changed."
            ),
            SchemaChangeInvalidOperationReasonEnum.VALUE_CHANGED: (
                "The current value of the property differs from the previous value stored in the operation."
            ),
            SchemaChangeInvalidOperationReasonEnum.ELEMENT_EXISTS: (
                "The branch's current schema already has the kind, attribute or relationship that the operation "
                "adds, or the name that it renames a kind to."
            ),
        },
    ),
)

SchemaChangeMigrationCountUnknownReason = Enum.from_enum(
    SchemaChangeMigrationCountUnknownReasonEnum,
    description=_describe_values(
        description=(
            "Why the impact cannot count a planned migration. It selects objects by what an earlier migration "
            "writes, and the impact counts every migration before any of them runs."
        ),
        values={
            SchemaChangeMigrationCountUnknownReasonEnum.KIND_RENAMED: (
                "An earlier migration renames the kind that this migration selects, or a kind that inherits from the "
                "generic that this migration selects."
            ),
            SchemaChangeMigrationCountUnknownReasonEnum.ATTRIBUTE_RENAMED: (
                "An earlier migration renames an attribute of the kind of this migration: the attribute that this "
                "migration selects by its new name, the attribute whose previous name this migration selects, or "
                "any attribute when this migration updates the kind as a whole."
            ),
            SchemaChangeMigrationCountUnknownReasonEnum.ATTRIBUTE_ADDED_OR_REMOVED: (
                "An earlier step adds or removes an attribute that this migration selects by name."
            ),
            SchemaChangeMigrationCountUnknownReasonEnum.INHERITANCE_CHANGED: (
                "An earlier migration adds or removes the generic that this migration selects in the inherit_from of "
                "a kind, or changes the inherit_from of the kind that this migration updates."
            ),
            SchemaChangeMigrationCountUnknownReasonEnum.KIND_REMOVED: (
                "An earlier migration removes a kind whose objects this migration selects, through a generic that the "
                "kind inherits from or as the peers of a relationship."
            ),
        },
    ),
)

SchemaChangeMigrationStatus = Enum.from_enum(
    SchemaChangeMigrationStatusEnum,
    description=_describe_values(
        description="Status of one migration that a step runs on the data of a branch.",
        values={SchemaChangeMigrationStatusEnum.PLANNED: "A migration that a step of an impact would run."},
    ),
)

SchemaChangeValidationResult = Enum.from_enum(
    SchemaChangeValidationResultEnum,
    description=_describe_values(
        description="Result of one constraint validation on one schema path.",
        values={
            SchemaChangeValidationResultEnum.ERROR: "The validation could not run.",
        },
    ),
)

SchemaOperationType = Enum.from_enum(
    SchemaOperationTypeEnum,
    description="Type of a schema operation: add, remove or change a property of a kind, or of an attribute or relationship.",
)

SchemaOperationNodeType = Enum.from_enum(
    SchemaOperationNodeTypeEnum,
    description="Whether a kind that a schema operation adds is a node or a generic.",
)

SchemaOperationSection = Enum.from_enum(
    SchemaOperationSectionEnum,
    description="Whether the element of a schema operation is an attribute or a relationship.",
)

SchemaPathType = Enum.from_enum(
    SchemaPathTypeEnum,
    description="Whether a schema path names a kind, an attribute or a relationship.",
)


def _describe_migration_cause(value: SchemaOperationCauseEnum | None) -> str:
    match value:
        case None:
            return "How an operation of a schema change caused a migration."
        case SchemaOperationCauseEnum.STATED:
            return (
                "The operation changes the value that the migration acts on, including when schema processing also "
                "calculated that value from a value that the operation changes."
            )
        case SchemaOperationCauseEnum.DERIVED:
            return (
                "Schema processing calculated the value that the migration acts on from the value that the operation "
                "changes, and the operation does not change that value itself."
            )


SchemaChangeMigrationCause = Enum.from_enum(
    SchemaOperationCauseEnum, name="SchemaChangeMigrationCause", description=_describe_migration_cause
)


def _describe_validation_cause(value: SchemaOperationCauseEnum | None) -> str:
    match value:
        case None:
            return "How an operation of a schema change caused a validation."
        case SchemaOperationCauseEnum.STATED:
            return (
                "The operation changes the value that the validation checks, including when schema processing also "
                "calculated that value from a value that the operation changes."
            )
        case SchemaOperationCauseEnum.DERIVED:
            return (
                "Schema processing calculated the value that the validation checks from the value that the operation "
                "changes, and the operation does not change that value itself."
            )


SchemaChangeValidationCause = Enum.from_enum(
    SchemaOperationCauseEnum, name="SchemaChangeValidationCause", description=_describe_validation_cause
)


class InfrahubSchemaChangeParent(ObjectType):
    """The applied schema change that a schema change follows."""

    id = ID(required=True)
    name = String(required=True)
    version = Int(required=True)
    branch = String(required=True)


class InfrahubSchemaChangeMigrationKindCount(ObjectType):
    kind = String(required=True)
    node_count = Int(required=True, description="The number of objects of this kind that the migration would change.")
    deleted_count = Int(
        required=True,
        description=(
            "The number of values that the migration would delete on these objects: objects, attribute values, or peers."
        ),
    )


class InfrahubSchemaChangeMigrationCause(ObjectType):
    """One operation that caused a migration."""

    position = Int(required=True, description="The position of the operation in its schema change.")
    cause = Field(SchemaChangeMigrationCause, required=True)


class InfrahubSchemaChangeValidationCause(ObjectType):
    """One operation that caused a validation."""

    position = Int(required=True, description="The position of the operation in its schema change.")
    cause = Field(SchemaChangeValidationCause, required=True)


class InfrahubSchemaChangeMigration(ObjectType):
    """One migration that a step runs on the data of a branch."""

    id = ID(required=True)
    position = Int(required=True, description="Order in the list of migrations of the step, from 0.")
    migration_name = String(required=True, description='For example "node.attribute.add".')
    path = String(
        required=True, description='Text form of the schema path, for example "schema/DcimCloudDevice/serial".'
    )
    path_type = Field(SchemaPathType, required=True)
    schema_kind = String(required=True)
    field_name = String(required=False)
    property_name = String(required=False)
    status = Field(SchemaChangeMigrationStatus, required=True)
    errors = List(of_type=NonNull(String), required=True)
    updated_at = DateTime(required=True, description="Time of the last status change.")
    kind_counts = List(
        of_type=NonNull(InfrahubSchemaChangeMigrationKindCount),
        required=False,
        description=(
            "For a planned migration, one entry for each kind of object it would change. Empty for a migration that "
            "ran. Null when the count is unknown, with the reason in kind_counts_unknown_reason. For BEFORE_MERGE, "
            "the count covers the nodes the merge would migrate at calculated_at. It excludes nodes created or "
            "changed after the calculation."
        ),
    )
    kind_counts_unknown_reason = Field(
        SchemaChangeMigrationCountUnknownReason,
        required=False,
        description="Why the impact does not count this planned migration. Null when kind_counts is set.",
    )
    causes = List(
        of_type=NonNull(InfrahubSchemaChangeMigrationCause),
        required=True,
        description=(
            "The operations of the schema change of the step that caused the migration, in the order of their "
            "position. Empty when no cause is recorded."
        ),
    )


class InfrahubSchemaChangeOperationMigrationEdge(ObjectType):
    cause = Field(SchemaChangeMigrationCause, required=True, description="How the operation caused the migration.")
    node = Field(InfrahubSchemaChangeMigration, required=True)


class InfrahubSchemaChangeOperationMigrations(ObjectType):
    """One page of the migrations that an operation of a schema change caused."""

    count = Int(required=True, description="Number of migrations that the operation caused.")
    edges = List(of_type=NonNull(InfrahubSchemaChangeOperationMigrationEdge), required=True)


class InfrahubSchemaChangeOperation(ObjectType):
    """One operation of a schema change; the operations apply in the order of `position`."""

    position = Int(required=True, description="Order in which the operation applies, from 0.")
    operation_type = Field(SchemaOperationType, required=True)
    kind = String(required=True)
    node_type = Field(SchemaOperationNodeType, required=False, description="Set for NODE_ADD.")
    section = Field(SchemaOperationSection, required=False, description="Set for the three ELEMENT types.")
    element_name = String(
        required=False,
        description=(
            "Name of the attribute or relationship. Set for the three ELEMENT types; "
            "for a rename, the name before the operation."
        ),
    )
    property_name = String(
        required=False, description="Name of the property, dotted when nested. Set for the two PROPERTY types."
    )
    value = GenericScalar(
        required=False,
        description=(
            "New value for a PROPERTY type, full definition for an ADD type. An added attribute or relationship "
            "also holds the order_weight that processing gave it when the file sets none."
        ),
    )
    previous_value = GenericScalar(
        required=False, description="Value before the change. Set for the two PROPERTY types."
    )
    migrations = Field(
        InfrahubSchemaChangeOperationMigrations,
        required=True,
        description=(
            "Migrations that the operation caused: those of the `steps` of the schema change, in the order of the "
            "applications, then the planned migrations of the impact of a staged schema change. "
            "Empty for an operation that a step left out."
        ),
        limit=Int(
            description=(
                f"Number of migrations to return. Default {SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT}, "
                f"maximum {SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT}, minimum 1."
            )
        ),
        offset=Int(description="Number of migrations to skip. Minimum 0."),
        resolver=schema_change_operation_migrations_resolver,
    )


class InfrahubSchemaChangeOperationEdge(ObjectType):
    node = Field(InfrahubSchemaChangeOperation, required=True)


class InfrahubSchemaChangeOperations(ObjectType):
    """One page of the operations of a schema change."""

    count = Int(required=True, description="Number of operations of the schema change.")
    edges = List(of_type=NonNull(InfrahubSchemaChangeOperationEdge), required=True)


class InfrahubSchemaChangeMigrationEdge(ObjectType):
    node = Field(InfrahubSchemaChangeMigration, required=True)


class InfrahubSchemaChangeMigrations(ObjectType):
    """One page of the migration records of a step, in the order of `position`."""

    count = Int(required=True, description="Number of migration records of the step.")
    edges = List(of_type=NonNull(InfrahubSchemaChangeMigrationEdge), required=True)


class InfrahubSchemaChangeFailingNode(ObjectType):
    """One node that fails a validation."""

    id = ID(required=True)
    kind = String(required=False, description="Current kind of the node.")
    display_label = String(
        required=False, description="Current display label of the node. Null when the node has no stored label."
    )
    detail = String(
        required=False,
        description=(
            "What the validation reported for this node, for example the value that is duplicated. Null when it "
            "reported nothing."
        ),
    )


class InfrahubSchemaChangeFailingNodeEdge(ObjectType):
    node = Field(InfrahubSchemaChangeFailingNode, required=True)


class InfrahubSchemaChangeFailingNodes(ObjectType):
    """One page of the failing nodes of a validation that the viewer can view."""

    total = Int(
        required=True,
        description="Number of nodes that fail the validation. Can be higher than the number of stored nodes.",
    )
    count = Int(
        required=True, description="Number of stored nodes that the viewer can view. The pages cover these nodes."
    )
    hidden_count = Int(
        required=True,
        description="Number of stored nodes on a kind that the viewer cannot view, or that no longer exist.",
    )
    edges = List(of_type=NonNull(InfrahubSchemaChangeFailingNodeEdge), required=True)


class InfrahubSchemaChangeValidation(ObjectType):
    """One constraint validation on one schema path."""

    id = ID(required=True)
    position = Int(
        required=True, description="Order in the list of validations of its step, impact or application, from 0."
    )
    constraint_name = String(
        required=True, description='Name of the constraint, for example "attribute.optional.update".'
    )
    path = String(
        required=True,
        description='Text form of the schema path, for example "schema/DcimDevice/serial/optional".',
    )
    path_type = Field(SchemaPathType, required=True)
    schema_kind = String(required=True)
    field_name = String(required=False)
    property_name = String(required=False)
    result = Field(SchemaChangeValidationResult, required=True)
    error = String(
        required=False,
        description="The reason for an ERROR, when available. Pre-merge checks and rebases omit checker errors.",
    )
    causes = List(
        of_type=NonNull(InfrahubSchemaChangeValidationCause),
        required=True,
        description=(
            "The operations of the schema change of the step that caused the validation, in the order of their "
            "position. Empty when no cause is recorded, including for data validations and the final check of a merge."
        ),
    )
    failing_nodes = Field(
        InfrahubSchemaChangeFailingNodes,
        required=True,
        limit=Int(
            description=(
                f"Number of nodes to return. Default {SCHEMA_CHANGE_FAILING_NODES_DEFAULT_LIMIT}, "
                f"maximum {SCHEMA_CHANGE_FAILING_NODES_MAX_LIMIT}, minimum 1."
            )
        ),
        offset=Int(description="Number of nodes to skip. Minimum 0."),
        resolver=schema_change_validation_failing_nodes_resolver,
    )


class InfrahubSchemaChangeValidationEdge(ObjectType):
    node = Field(InfrahubSchemaChangeValidation, required=True)


class InfrahubSchemaChangeValidations(ObjectType):
    """One page of the validation records of a step, an impact or an application, in the order of `position`."""

    count = Int(required=True, description="Number of validation records, on all pages.")
    edges = List(of_type=NonNull(InfrahubSchemaChangeValidationEdge), required=True)


class InfrahubSchemaChangeStepSchemaChange(ObjectType):
    """The schema change of a step. Its version is null until the schema change is applied."""

    id = ID(required=True)
    name = String(required=True)
    version = Int(required=False)
    branch = String(required=True)
    status = Field(SchemaChangeStatus, required=True)


class InfrahubSchemaChangeLeftOutOperation(ObjectType):
    """One operation of a schema change that a step did not apply."""

    reason = Field(SchemaChangeLeftOutReason, required=True)
    operation = Field(
        InfrahubSchemaChangeOperation,
        required=True,
        description=(
            "The operation as its schema change stores it. Its `migrations` is always empty, because the step ran "
            "nothing for it."
        ),
    )


class InfrahubSchemaChangeStep(ObjectType):
    """One schema change inside an application or an impact."""

    id = ID(required=True)
    position = Int(required=True, description="Order inside the application or the impact, from 0.")
    direction = Field(SchemaChangeStepDirection, required=True)
    status = Field(SchemaChangeStepStatus, required=True)
    at = DateTime(
        required=False,
        description="Timestamp of the graph writes of the step. Null until the step starts, and in an impact.",
    )
    application = Field(
        lambda: InfrahubSchemaChangeApplication,
        required=False,
        description="The load, merge, rebase or apply that holds the step. Null for a step of an impact.",
    )
    summary = String(required=True, description="Summary of the schema change. Kept when the schema change is deleted.")
    schema_change = Field(
        InfrahubSchemaChangeStepSchemaChange,
        required=False,
        description=(
            "The schema change of the step. After a successful merge, a step with the direction BRANCH_ON_DEFAULT "
            "returns the default branch's copy. Null for a skipped step whose schema change was deleted, by the deletion "
            "of its branch or by a rebase that left out all its operations."
        ),
        resolver=schema_change_step_schema_change_resolver,
    )
    left_out_operations = List(
        of_type=NonNull(InfrahubSchemaChangeLeftOutOperation),
        required=True,
        description="The operations of the schema change that the step did not apply, each with its reason.",
        resolver=schema_change_step_left_out_operations_resolver,
    )
    error = String(required=False, description="The refusal reason of a CONFLICT step, or the error of a FAILED step.")
    target_version = Int(
        required=False,
        resolver=schema_change_step_target_version_resolver,
        description=(
            "Version of the schema change on the branch that the step applies it to. For a step of a before-merge "
            "result: the version it would get on the default branch if the merge ran now. For an applied step of a merge "
            "with the direction BRANCH_ON_DEFAULT: the version of the default branch's copy. Null for a skipped step, for "
            "a step that is not applied yet, for the other directions, and for a step of a rebase or a staged impact."
        ),
    )
    migrations = Field(
        InfrahubSchemaChangeMigrations,
        required=True,
        limit=Int(
            description=(
                f"Number of migration records to return. Default {SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT}, "
                f"maximum {SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT}, minimum 1."
            )
        ),
        offset=Int(description="Number of migration records to skip. Minimum 0."),
        resolver=schema_change_migrations_resolver,
    )
    validations = Field(
        InfrahubSchemaChangeValidations,
        required=True,
        description=(
            "The validations of this schema change in an impact, or in a rebase, which runs them before its first "
            "write. Empty for a step of another application: a merge validates after its last step, in "
            "`final_validations`."
        ),
        limit=Int(
            description=(
                f"Number of validation records to return. Default {SCHEMA_CHANGE_VALIDATIONS_DEFAULT_LIMIT}, "
                f"maximum {SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT}, minimum 1."
            )
        ),
        offset=Int(description="Number of validation records to skip. Minimum 0."),
        constraint_name=String(
            description=(
                'Return only the validations of the constraint with this name, for example "attribute.optional.update". '
                "The count then counts only those."
            )
        ),
        resolver=schema_change_step_validations_resolver,
    )


class InfrahubSchemaChangeStepEdge(ObjectType):
    node = Field(InfrahubSchemaChangeStep, required=True)


class InfrahubSchemaChangeSteps(ObjectType):
    """One page of the steps of an application or of an impact, in the order of `position`, or of a schema change."""

    count = Int(required=True, description="Number of steps, on all pages.")
    edges = List(of_type=NonNull(InfrahubSchemaChangeStepEdge), required=True)


class InfrahubSchemaChangeApplication(ObjectType):
    """A schema change application, merge attempt or rebase attempt. A refused merge or rebase can have no steps."""

    id = ID(required=True)
    type = Field(SchemaChangeApplicationType, required=True)
    status = Field(SchemaChangeApplicationStatus, required=True)
    target_branch = String(
        required=True,
        description=(
            "Branch that the schema changes were applied to. For a merge: the default branch. For a rebase: the "
            "branch that was rebased."
        ),
    )
    source_branch = String(
        required=False,
        description=(
            "Branch that the schema changes come from, when they cross from one branch to another. For a merge: the "
            "branch that was merged. For a rebase: the default branch. Null for a load and an apply."
        ),
    )
    branched_from = DateTime(
        required=False,
        description="The `branched_from` of the branch before a rebase. Null for a load, a merge and an apply.",
    )
    at = DateTime(
        required=True,
        description=(
            "For a load: the timestamp of its graph writes. For a merge: the merge timestamp. For an apply: the time "
            "the apply started. For a rebase: the rebase time, which is the new `branched_from` of the branch after a "
            "successful rebase."
        ),
    )
    error = String(required=False, description="Set when the status is REFUSED, FAILED or ROLLED_BACK.")
    created_at = DateTime(required=True)
    updated_at = DateTime(required=True)
    steps = Field(
        InfrahubSchemaChangeSteps,
        required=True,
        description=(
            "The steps of the application. For a rebase: one for each schema change of the default branch that the "
            "rebase applied to the branch, then one for each schema change of the branch. Each step of a rebase holds "
            "its migrations and the validations that ran before the first write."
        ),
        limit=Int(
            description=(
                f"Number of steps to return. Default {SCHEMA_CHANGE_STEPS_DEFAULT_LIMIT}, "
                f"maximum {SCHEMA_CHANGE_STEPS_MAX_LIMIT}, minimum 1."
            )
        ),
        offset=Int(description="Number of steps to skip. Minimum 0."),
        resolver=schema_change_application_steps_resolver,
    )
    final_validations = Field(
        InfrahubSchemaChangeValidations,
        required=True,
        description=(
            "The validations that a merge runs once after its last step, on the difference between the default "
            "branch's schema at `branched_from` and after the last step, which holds the schema changes of both "
            "branches. For a rebase: first the validations of constraints raised by data changes on the branch that "
            "belong to no schema change, which ran before the first write, then the same validations as for a merge, "
            "which the rebase runs on the branch after its last step. Empty for a load, an apply, and a merge that did "
            "not reach its last step."
        ),
        limit=Int(
            description=(
                f"Number of validation records to return. Default {SCHEMA_CHANGE_VALIDATIONS_DEFAULT_LIMIT}, "
                f"maximum {SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT}, minimum 1."
            )
        ),
        offset=Int(description="Number of validation records to skip. Minimum 0."),
        resolver=schema_change_final_validations_resolver,
    )


class InfrahubSchemaChangeInvalidOperation(ObjectType):
    position = Int(required=True, description="The position of the operation in its schema change.")
    reason = Field(SchemaChangeInvalidOperationReason, required=True)
    current_value = GenericScalar(
        required=False,
        description=(
            "The branch's current value, as JSON. Null for ELEMENT_REMOVED; the definition of the element on the "
            "branch for ELEMENT_EXISTS."
        ),
    )


class InfrahubSchemaChangeImpact(ObjectType):
    """What one or more schema changes would run on a branch, calculated without applying them."""

    id = String(required=True)
    impact_type = Field(SchemaChangeImpactType, required=True)
    status = Field(
        SchemaChangeImpactStatus,
        required=True,
        description=(
            "WAITING, RUNNING, DONE or FAILED. A calculation is WAITING until a worker starts it, however long that "
            "takes. For BEFORE_MERGE, a calculation that stopped returns FAILED. A request returns a calculation "
            "that is still WAITING when it is made at most main.merge_failure_grace_period_seconds seconds after the "
            "request of that calculation, and replaces it when it is made later. "
            "A staged impact RUNNING for longer than "
            f"{_STAGED_IMPACT_LOCK_TTL_MINUTES} minutes can still be running. A staged impact stays RUNNING when "
            "its worker stopped before it could store its result, and stays WAITING when its calculation could "
            "not be submitted and the impact could not be set to FAILED. "
            "Run SchemaChangeStagedImpactCalculate to replace it; the new calculation starts at "
            f"most {_STAGED_IMPACT_LOCK_TTL_MINUTES} minutes after a worker stopped."
        ),
    )
    stage = String(
        required=False,
        description=(
            'What a running calculation is doing, for example "Updating the diff of the branch". '
            "Null when the calculation is not running."
        ),
    )
    calculated_at = DateTime(
        required=True,
        description=(
            "The time the calculation started reading the branch, or the time it was requested while it runs. For a "
            "completed BEFORE_MERGE result, the time up to which its diff holds the changes of both branches."
        ),
    )
    calculated_by = String(required=True)
    task_id = String(
        required=False,
        description="The ID of the task that calculates this impact. Its log holds the details of a failed calculation.",
    )
    error = String(
        required=False,
        description="Why the calculation failed. When it names a stage, the log of the task task_id holds the details.",
    )
    out_of_date = Boolean(
        required=False,
        description=(
            "True after a schema change on the branch or a rebase of the branch. For BEFORE_MERGE, also true "
            "after a schema change on the default branch, staging or discarding a schema change on the branch, "
            "or changing the selected branch of a conflict on a schema vertex. A data change does not set it. "
            "Null while the calculation runs or when it failed."
        ),
        resolver=schema_change_impact_out_of_date_resolver,
    )
    data_changed = Boolean(
        required=False,
        description=(
            "Whether data changed after the calculation. For a staged impact, true when an object of a kind that a "
            "migration or validation of this impact names, or of a kind that inherits from it, was created, changed "
            "or deleted on this branch or on the global branch. A change to a peer of another kind is not read, "
            "although a constraint can involve it. For BEFORE_MERGE, true when branch-aware data of any kind was "
            "created, changed or deleted on this branch or on the default branch. Branch-agnostic and branch-local "
            "data is not read, and a schema change counts, because it also changes objects. Null while the "
            "calculation waits or runs, or when it failed. The changes made on every branch after the calculation "
            "are read up to a limit, so null also when none of the changes read is such a change and more changes "
            "were made after the calculation."
        ),
        resolver=schema_change_impact_data_changed_resolver,
    )
    invalid_operations = List(
        of_type=NonNull(InfrahubSchemaChangeInvalidOperation),
        required=True,
        description=(
            "The operations that no longer fit the branch's current schema. The staged schema change cannot be "
            "applied while this list is not empty."
        ),
    )
    schema_error = String(
        required=False,
        description=(
            "When every operation fits, the error of the schema they produce when that schema is not valid. The "
            "staged schema change cannot be applied while it is set."
        ),
    )
    refusals = List(
        of_type=NonNull(String),
        required=True,
        description=(
            "For BEFORE_MERGE: the refusals of the merge as a whole, which belong to no step. The result is refused "
            "when the list is not empty, so read it before the steps. The refusals of one step are on that step. "
            "A refusal names a number of nodes and no node ID. Empty for a staged impact."
        ),
    )
    data_validations = Field(
        InfrahubSchemaChangeValidations,
        required=True,
        description=(
            "For BEFORE_MERGE, the validations of constraints raised by data changes on the branch that belong to "
            "no schema change. The result is refused when any validation did not pass. Empty for a staged impact."
        ),
        limit=Int(
            description=(
                f"Number of validation records to return. Default {SCHEMA_CHANGE_VALIDATIONS_DEFAULT_LIMIT}, "
                f"maximum {SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT}, minimum 1."
            )
        ),
        offset=Int(description="Number of validation records to skip. Minimum 0."),
        resolver=schema_change_impact_data_validations_resolver,
    )
    merge_application = Field(
        InfrahubSchemaChangeApplication,
        required=False,
        resolver=schema_change_impact_merge_application_resolver,
        description=(
            "For BEFORE_MERGE, the latest stored merge application of the branch. A refused merge can have no "
            "steps. Null when no application is stored or the impact is of another type."
        ),
    )
    steps = Field(
        InfrahubSchemaChangeSteps,
        required=True,
        limit=Int(
            description=(
                f"Number of steps to return. Default {SCHEMA_CHANGE_STEPS_DEFAULT_LIMIT}, "
                f"maximum {SCHEMA_CHANGE_STEPS_MAX_LIMIT}, minimum 1."
            )
        ),
        offset=Int(description="Number of steps to skip. Minimum 0."),
        resolver=schema_change_impact_steps_resolver,
    )


class InfrahubSchemaChangeNode(ObjectType):
    """One change to the schema of a branch, made of one or more operations."""

    id = ID(required=True)
    name = String(
        required=True,
        description='"<version, five digits>_<summary>", or the summary when there is no version.',
    )
    summary = String(required=True)
    version = Int(required=False, description="Null unless the status is APPLIED.")
    status = Field(SchemaChangeStatus, required=True)
    source = Field(SchemaChangeSource, required=True)
    branch = String(required=True)
    created_at = DateTime(required=True)
    updated_at = DateTime(required=True, description="Time of the last change of the record.")
    applied_at = DateTime(
        required=False,
        description="Timestamp at which the schema was written to the branch. Null unless the status is APPLIED.",
    )
    parent = Field(
        InfrahubSchemaChangeParent,
        required=False,
        description=(
            "The applied schema change that this one follows. Null for the first schema change of main, for a "
            "branch's first schema change when main has none, and for a schema change without a version."
        ),
    )
    operations = Field(
        InfrahubSchemaChangeOperations,
        required=True,
        limit=Int(
            description=(
                f"Number of operations to return. Default {SCHEMA_CHANGE_OPERATIONS_DEFAULT_LIMIT}, "
                f"maximum {SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT}, minimum 1."
            )
        ),
        offset=Int(description="Number of operations to skip. Minimum 0."),
        resolver=schema_change_operations_resolver,
    )
    steps = Field(
        InfrahubSchemaChangeSteps,
        required=True,
        description=(
            "The steps of the schema change, one for each load, merge or apply that holds it and for the rebase of its "
            "branch, in the order of the `at` of their applications. Each step names its application in `application`. "
            "A rebase of another branch that applied the schema change to that branch is not listed: "
            "InfrahubSchemaChangeRebaseApplication returns it."
        ),
        limit=Int(
            description=(
                f"Number of steps to return. Default {SCHEMA_CHANGE_STEPS_DEFAULT_LIMIT}, "
                f"maximum {SCHEMA_CHANGE_STEPS_MAX_LIMIT}, minimum 1."
            )
        ),
        offset=Int(description="Number of steps to skip. Minimum 0."),
        resolver=schema_change_steps_resolver,
    )
    impact = Field(
        InfrahubSchemaChangeImpact,
        required=False,
        description=(
            "The impact of this schema change, or null when it has none. Only a staged schema change has an impact."
        ),
        resolver=schema_change_impact_resolver,
    )
    expected_version = Int(
        required=False,
        description="The version an apply would assign when this field is read. Null when the schema change is not staged.",
        resolver=schema_change_expected_version_resolver,
    )


class InfrahubSchemaChangeEdge(ObjectType):
    node = Field(InfrahubSchemaChangeNode, required=True)


class InfrahubSchemaChanges(ObjectType):
    """One page of the schema changes of a branch."""

    count = Int(required=True, description="Number of schema changes that match, on all pages.")
    edges = List(of_type=NonNull(InfrahubSchemaChangeEdge), required=True)
