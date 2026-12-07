from __future__ import annotations

from typing import TYPE_CHECKING

from graphene import ID, DateTime, Enum, Field, Int, List, NonNull, ObjectType, String
from graphene.types.generic import GenericScalar

from infrahub.core.constants import SchemaOperationCause as SchemaOperationCauseEnum
from infrahub.core.constants import SchemaPathType as SchemaPathTypeEnum
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_APPLICATIONS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_APPLICATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_FAILING_NODES_DEFAULT_LIMIT,
    SCHEMA_CHANGE_FAILING_NODES_MAX_LIMIT,
    SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_OPERATIONS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_STEPS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_STEPS_MAX_LIMIT,
    SCHEMA_CHANGE_VALIDATIONS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT,
)
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus as SchemaChangeApplicationStatusEnum
from infrahub.core.schema_change.enums import SchemaChangeApplicationType as SchemaChangeApplicationTypeEnum
from infrahub.core.schema_change.enums import SchemaChangeLeftOutReason as SchemaChangeLeftOutReasonEnum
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
    schema_change_applications_resolver,
    schema_change_final_validations_resolver,
    schema_change_migrations_resolver,
    schema_change_operation_migrations_resolver,
    schema_change_operations_resolver,
    schema_change_step_left_out_operations_resolver,
    schema_change_step_schema_change_resolver,
    schema_change_step_validations_resolver,
    schema_change_steps_resolver,
    schema_change_validation_failing_nodes_resolver,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from infrahub.utils import InfrahubStringEnum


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
            SchemaChangeApplicationTypeEnum.REBASE: "No application has this type yet.",
        },
    ),
)

SchemaChangeApplicationStatus = Enum.from_enum(
    SchemaChangeApplicationStatusEnum,
    description=_describe_values(
        description="Status of one load, merge or rebase that applied schema changes to a branch.",
        values={
            SchemaChangeApplicationStatusEnum.REFUSED: (
                "A merge that was refused before any write to the default branch."
            ),
            SchemaChangeApplicationStatusEnum.FAILED: (
                "A load that failed, or a merge that stopped and is not rolled back yet."
            ),
            SchemaChangeApplicationStatusEnum.ROLLED_BACK: "A merge that failed and whose writes were rolled back.",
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

SchemaChangeStepStatus = Enum.from_enum(
    SchemaChangeStepStatusEnum,
    description=_describe_values(
        description=(
            "Status of a step. A step of an application is WAITING, RUNNING, APPLIED, FAILED, ROLLED_BACK, SKIPPED or "
            "NOT_REACHED. A step of an impact is PASSES, WOULD_FAIL, CONFLICT, NOT_CHECKED or SKIPPED."
        ),
        values={
            SchemaChangeStepStatusEnum.ROLLED_BACK: "The step was applied, and a later step of the same merge failed.",
            SchemaChangeStepStatusEnum.SKIPPED: "Every operation of the step was left out.",
            SchemaChangeStepStatusEnum.NOT_REACHED: "The merge was refused, or failed before this step started.",
            SchemaChangeStepStatusEnum.WOULD_FAIL: "At least one validation failed or could not run.",
            SchemaChangeStepStatusEnum.CONFLICT: (
                "The schema change cannot be applied to the schema of its target branch."
            ),
            SchemaChangeStepStatusEnum.NOT_CHECKED: "A step before this one has the status CONFLICT.",
        },
    ),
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
            SchemaChangeLeftOutReasonEnum.ALREADY_RENAMED_ON_DEFAULT_BRANCH: (
                "Both sides renamed the element, and gave it the same last name."
            ),
            SchemaChangeLeftOutReasonEnum.ALREADY_RENAMED_ON_BRANCH: (
                "Both sides renamed the element, and gave it the same last name."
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
            SchemaChangeValidationResultEnum.ERROR: "The validation could not run. `error` holds the reason.",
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


class InfrahubSchemaChangeParent(ObjectType):
    """The applied schema change that a schema change follows."""

    id = ID(required=True)
    name = String(required=True)
    version = Int(required=True)
    branch = String(required=True)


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
            "Migrations that the operation caused, in every step of an application of the schema change. Empty for "
            "an operation that a step left out."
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
    kind = String(required=False, description="Current kind of the node. Null when the node no longer exists.")
    display_label = String(
        required=False,
        description="Current display label of the node. Null when the node no longer exists or has no stored label.",
    )
    detail = String(
        required=False,
        description=(
            "What the validation reported for this node, for example the value that is duplicated. Null when it "
            "reported nothing, or when the node no longer exists."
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
    hidden_count = Int(required=True, description="Number of stored nodes on a kind that the viewer cannot view.")
    edges = List(of_type=NonNull(InfrahubSchemaChangeFailingNodeEdge), required=True)


class InfrahubSchemaChangeValidation(ObjectType):
    """One constraint validation on one schema path."""

    id = ID(required=True)
    position = Int(required=True, description="Order in the list of validations of its step or application, from 0.")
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
    error = String(required=False, description="Set when the result is ERROR.")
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
    """One page of the validation records of a step or of the final check of a merge, in the order of `position`."""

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
    summary = String(required=True, description="Summary of the schema change. Kept when the schema change is deleted.")
    schema_change = Field(
        InfrahubSchemaChangeStepSchemaChange,
        required=False,
        description=(
            "The schema change of the step. After a successful merge, a step with the direction BRANCH_ON_DEFAULT "
            "returns the default branch's copy. Null for a skipped step whose branch was deleted."
        ),
        resolver=schema_change_step_schema_change_resolver,
    )
    source_schema_change_id = ID(required=True, description="ID of the schema change whose operations the step read.")
    left_out_operations = List(
        of_type=NonNull(InfrahubSchemaChangeLeftOutOperation),
        required=True,
        description="The operations of the schema change that the step did not apply, each with its reason.",
        resolver=schema_change_step_left_out_operations_resolver,
    )
    error = String(required=False, description="The refusal reason of a CONFLICT step, or the error of a FAILED step.")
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
            "The validations of this schema change in an impact. Empty for a step of an application: a merge "
            "validates after its last step, in `final_validations`."
        ),
        limit=Int(
            description=(
                f"Number of validation records to return. Default {SCHEMA_CHANGE_VALIDATIONS_DEFAULT_LIMIT}, "
                f"maximum {SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT}, minimum 1."
            )
        ),
        offset=Int(description="Number of validation records to skip. Minimum 0."),
        resolver=schema_change_step_validations_resolver,
    )


class InfrahubSchemaChangeStepEdge(ObjectType):
    node = Field(InfrahubSchemaChangeStep, required=True)


class InfrahubSchemaChangeSteps(ObjectType):
    """One page of the steps of an application or of an impact, in the order of `position`."""

    count = Int(required=True, description="Number of steps, on all pages.")
    edges = List(of_type=NonNull(InfrahubSchemaChangeStepEdge), required=True)


class InfrahubSchemaChangeApplication(ObjectType):
    """One load, merge or rebase that applied one or more schema changes to a branch."""

    id = ID(required=True)
    type = Field(SchemaChangeApplicationType, required=True)
    status = Field(SchemaChangeApplicationStatus, required=True)
    branch = String(
        required=True,
        description="Branch that the schema changes were applied to. For a merge: the default branch.",
    )
    source_branch = String(required=False, description="Branch that was merged. Null for a load.")
    branched_from = DateTime(
        required=False,
        description="The `branched_from` of the branch before a rebase. Null for a load and a merge.",
    )
    at = DateTime(
        required=True,
        description="For a load: the timestamp of its graph writes. For a merge: the merge timestamp.",
    )
    error = String(required=False, description="Set when the status is REFUSED, FAILED or ROLLED_BACK.")
    created_at = DateTime(required=True)
    updated_at = DateTime(required=True)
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
        resolver=schema_change_steps_resolver,
    )
    final_validations = Field(
        InfrahubSchemaChangeValidations,
        required=True,
        description=(
            "The validations that a merge runs once after its last step, on the difference between the default "
            "branch's schema at `branched_from` and after the last step, which holds the schema changes of both "
            "branches. Empty for a load, and for a merge that did not reach its last step."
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


class InfrahubSchemaChangeApplicationEdge(ObjectType):
    node = Field(InfrahubSchemaChangeApplication, required=True)


class InfrahubSchemaChangeApplications(ObjectType):
    """One page of the applications that hold a step of a schema change, in the order of `at`."""

    count = Int(required=True, description="Number of applications of the schema change.")
    edges = List(of_type=NonNull(InfrahubSchemaChangeApplicationEdge), required=True)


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
    applications = Field(
        InfrahubSchemaChangeApplications,
        required=True,
        limit=Int(
            description=(
                f"Number of applications to return. Default {SCHEMA_CHANGE_APPLICATIONS_DEFAULT_LIMIT}, "
                f"maximum {SCHEMA_CHANGE_APPLICATIONS_MAX_LIMIT}, minimum 1."
            )
        ),
        offset=Int(description="Number of applications to skip. Minimum 0."),
        resolver=schema_change_applications_resolver,
    )


class InfrahubSchemaChangeEdge(ObjectType):
    node = Field(InfrahubSchemaChangeNode, required=True)


class InfrahubSchemaChanges(ObjectType):
    """One page of the schema changes of a branch."""

    count = Int(required=True, description="Number of schema changes that match, on all pages.")
    edges = List(of_type=NonNull(InfrahubSchemaChangeEdge), required=True)
