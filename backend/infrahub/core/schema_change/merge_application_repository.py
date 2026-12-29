from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, TypedDict

from infrahub_sdk.uuidt import UUIDT

from infrahub.core.branch import Branch
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.constants import SCHEMA_OPERATION_FORMAT_VERSION
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeMigrationStatus,
    SchemaChangeStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
)
from infrahub.core.schema_change.impact.records import build_validation_record
from infrahub.core.schema_change.models import (
    SchemaChange,
    SchemaChangeApplication,
    SchemaChangeMigration,
    SchemaChangeStep,
    StoredLeftOutOperation,
)
from infrahub.core.schema_change.operations import build_schema_change_summary
from infrahub.core.schema_change.protocols import MergeApplicationStore
from infrahub.core.schema_change.queries.impact import WRITE_STEP_VALIDATIONS_SUBQUERY
from infrahub.core.schema_change.queries.owned import branch_of_schema_change, delete_owned_schema_changes
from infrahub.core.timestamp import Timestamp
from infrahub.database import retry_db_transaction
from infrahub.exceptions import BranchNotFoundError

if TYPE_CHECKING:
    from collections.abc import Collection, Generator, Mapping, Sequence

    from infrahub.core.query import CypherValue
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.record_serializer import (
        RecordProperties,
        SchemaChangeRecordSerializer,
        ValidationCreateParameter,
    )
    from infrahub.core.schema_change.replay.planner import PlannedStep, StoredSchemaChange
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.database import InfrahubDatabase

CLOSED_MERGE_STATUSES = frozenset(
    {
        SchemaChangeApplicationStatus.REFUSED,
        SchemaChangeApplicationStatus.FAILED,
        SchemaChangeApplicationStatus.ROLLED_BACK,
    }
)
"""The statuses of a merge that did not write its schema changes to the default branch."""

UNAPPLIED_STATUSES = frozenset(SchemaChangeApplicationStatus) - {SchemaChangeApplicationStatus.APPLIED}
"""Every status except applied."""

FAILED_MIGRATION_STATUSES = (SchemaChangeMigrationStatus.FAILED, SchemaChangeMigrationStatus.RUNNING)
"""The statuses of the migration record of a migration that returned errors, or that raised."""


class ApplicationBranchProperty(Enum):
    """The properties of an application that can name the branch of the user."""

    SOURCE_BRANCH = "source_branch"
    TARGET_BRANCH = "target_branch"


@dataclass(frozen=True)
class ApplicationScope:
    """The applications that one operation of a branch creates, reads and deletes."""

    application_type: SchemaChangeApplicationType
    branch_property: ApplicationBranchProperty
    """The property that names the branch of the user, which the queries write into their text."""

    @property
    def stores_branched_from(self) -> bool:
        """Whether an application stores the `branched_from` that the branch of the user had before the operation."""
        return self.application_type is SchemaChangeApplicationType.REBASE

    @property
    def stores_validation_errors(self) -> bool:
        """Whether a validation record stores the text of its error, which can hold a message of the database."""
        return self.application_type is SchemaChangeApplicationType.MERGE


def _record_properties(value: CypherValue, label: str) -> Mapping[str, CypherValue]:
    if not isinstance(value, dict):
        raise ValueError(f"The column {label} does not hold the properties of a record")
    return value


def _optional_record_properties(value: CypherValue, label: str) -> Mapping[str, CypherValue] | None:
    if value is None:
        return None
    return _record_properties(value=value, label=label)


class StoredSchemaChangeStepParameter(TypedDict):
    """A step to create for a schema change that is stored."""

    properties: RecordProperties
    schema_change_id: str


class OwnedSchemaChangeStepParameter(TypedDict):
    """A step to create with its schema change, which the application of the step owns."""

    properties: RecordProperties
    schema_change: RecordProperties
    operations: list[RecordProperties]


class MergeApplicationCreateQuery(Query):
    """Create the application of a merge or a rebase, the schema changes that it owns, and its steps, each linked to its schema change.

    Nothing is created, and the query returns no row, when the schema change of a step of `stored_steps` is not stored.
    """

    name = "schema-change-merge-application-create"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = True

    def __init__(
        self,
        application_properties: RecordProperties,
        stored_steps: Sequence[StoredSchemaChangeStepParameter],
        owned_steps: Sequence[OwnedSchemaChangeStepParameter],
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params["application"] = application_properties
        self.params["stored_steps"] = list(stored_steps)
        self.params["owned_steps"] = list(owned_steps)
        query = (
            """
        UNWIND $stored_steps AS planned
        MATCH (schema_change:%(schema_change_label)s {uuid: planned.schema_change_id})
        WITH collect({schema_change: schema_change, properties: planned.properties}) AS stored
        WHERE size(stored) = size($stored_steps)
        CREATE (application:%(application_label)s $application)
        WITH application, stored
        CALL (application) {
            UNWIND $owned_steps AS planned
            CREATE (schema_change:%(schema_change_label)s)
            SET schema_change = planned.schema_change
            CREATE (application)-[:%(application_has_schema_change)s]->(schema_change)
            WITH schema_change, planned
            CALL (schema_change, planned) {
                UNWIND planned.operations AS operation_properties
                CREATE (operation:%(operation_label)s)
                SET operation = operation_properties
                CREATE (schema_change)-[:%(has_operation)s]->(operation)
            }
            RETURN collect({schema_change: schema_change, properties: planned.properties}) AS owned
        }
        WITH application, stored + owned AS items
        CALL (application, items) {
            UNWIND items AS item
            WITH application, item.schema_change AS schema_change, item.properties AS properties
            CREATE (step:%(step_label)s)
            SET step = properties
            CREATE (application)-[:%(application_has_step)s]->(step)
            CREATE (schema_change)-[:%(schema_change_has_step)s]->(step)
            RETURN count(step) AS nbr_steps
        }
        RETURN application.uuid AS application_id, nbr_steps
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["application_id", "nbr_steps"]


class MergeStepStatusUpdateQuery(Query):
    """Set the status of a step of a running application, and its timestamp when one is given.

    A step of an application with another status, such as one that was rolled back, is left as it is.
    """

    name = "schema-change-merge-step-status-update"
    type = QueryType.WRITE
    insert_return = False

    def __init__(
        self, step_id: str, status: SchemaChangeStepStatus, at: str | None, updated_at: str, **kwargs: Any
    ) -> None:
        super().__init__(**kwargs)
        self.params["step_id"] = step_id
        self.params["status"] = status.value
        self.params["running_application_status"] = SchemaChangeApplicationStatus.RUNNING.value
        self.params["updated_at"] = updated_at
        query = (
            """
        MATCH (step:%(step_label)s {uuid: $step_id})<-[:%(application_has_step)s]-(application:%(application_label)s)
        WHERE application.status = $running_application_status
        SET step.status = $status,
            step.updated_at = $updated_at
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        if at is not None:
            self.params["at"] = at
            self.add_to_query("SET step.at = $at")
        self.add_to_query("RETURN step.uuid AS step_id")
        self.return_labels = ["step_id"]

    def get_data(self) -> bool:
        """Return whether the status was written."""
        return self.get_result() is not None


class ApplicationStepValidationsParameter(TypedDict):
    """The validation records to create under one stored step."""

    step_id: str
    validations: list[ValidationCreateParameter]


class ApplicationStepValidationCreateQuery(Query):
    """Create the validation records of stored steps, and an edge from each stored operation that caused one.

    The operations are those of the schema change of the step. A cause whose operation position that schema change
    does not hold creates no edge, and the record is created without it.
    """

    name = "schema-change-application-step-validation-create"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = True

    def __init__(self, steps: Sequence[ApplicationStepValidationsParameter], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["steps"] = [dict(step) for step in steps]
        query = (
            """
        UNWIND $steps AS planned
        MATCH (step:%(step_label)s {uuid: planned.step_id})
        CALL (step) {
            MATCH (step)<-[:%(schema_change_has_step)s]-(:%(schema_change_label)s)
                -[:%(has_operation)s]->(operation:%(operation_label)s)
            RETURN collect(operation) AS operations
        }
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.add_to_query(WRITE_STEP_VALIDATIONS_SUBQUERY)
        self.add_to_query("RETURN step.uuid AS step_id")
        self.return_labels = ["step_id"]


class MergeFinalValidationCreateQuery(Query):
    """Create validation records that hang from an application directly, with no edge from an operation.

    The positions given start at zero, and the positions stored continue after those of the records that the application
    already has.
    """

    name = "schema-change-merge-final-validation-create"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = True

    def __init__(self, application_id: str, validations: Sequence[RecordProperties], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["application_id"] = application_id
        self.params["validations"] = list(validations)
        query = (
            """
        MATCH (application:%(application_label)s {uuid: $application_id})
        WITH application,
            COUNT { (application)-[:%(application_has_validation)s]->(:%(validation_label)s) } AS nbr_stored
        CALL (application, nbr_stored) {
            UNWIND $validations AS validation
            CREATE (record:%(validation_label)s)
            SET record = validation
            SET record.position = nbr_stored + validation.position
            CREATE (application)-[:%(application_has_validation)s]->(record)
        }
        RETURN application.uuid AS application_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["application_id"]


@dataclass(frozen=True)
class MergeStepLinkQueryResult:
    step: Mapping[str, CypherValue]
    schema_change: Mapping[str, CypherValue] | None
    """The schema change that the step is linked to; none for a step whose schema change was deleted."""

    nbr_operations: int
    """The number of operations of that schema change."""


class MergeStepLinkQuery(Query):
    """Return each step of an application with the schema change that it is linked to and its branch."""

    name = "schema-change-merge-step-link"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(self, application_id: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["application_id"] = application_id
        query = """
        MATCH (application:%(application_label)s {uuid: $application_id})
            -[:%(application_has_step)s]->(step:%(step_label)s)
        OPTIONAL MATCH (step)<-[:%(schema_change_has_step)s]-(schema_change:%(schema_change_label)s)
        RETURN step {.*} AS step_record, schema_change {.*, branch: %(branch)s} AS schema_change_record,
            COUNT { (schema_change)-[:%(has_operation)s]->(:%(operation_label)s) } AS nbr_operations
        """ % {
            **CYPHER_NAMES,
            "branch": branch_of_schema_change(schema_change="schema_change", step="step", application="application"),
        }
        self.add_to_query(query)
        self.return_labels = ["step_record", "schema_change_record", "nbr_operations"]

    def get_data(self) -> Generator[MergeStepLinkQueryResult]:
        for result in self.get_results():
            yield MergeStepLinkQueryResult(
                step=_record_properties(value=result.get(label="step_record"), label="step_record"),
                schema_change=_optional_record_properties(
                    value=result.get(label="schema_change_record"), label="schema_change_record"
                ),
                nbr_operations=result.get_as_type(label="nbr_operations", return_type=int),
            )


class MergeApplicationCompleteQuery(Query):
    """Set the running application of a merge to applied, and write one schema change for each copy given.

    An application with another status, such as one that was rolled back, is left as it is and nothing is written.

    For each copy, the query creates the schema change with its operations, moves the step from the schema change
    that it is linked to onto the new one, and moves each edge to a migration record of the step from the operation
    at a stored position onto the new operation that copies it. It then links each new schema change to its parent.
    A copy whose step is not a step of the application, or is linked to no schema change, writes nothing.
    """

    name = "schema-change-merge-application-complete"
    type = QueryType.WRITE
    insert_return = False

    def __init__(
        self,
        application_id: str,
        copies: Sequence[Mapping[str, object]],
        parents: Sequence[Mapping[str, str]],
        updated_at: str,
        **kwargs: Any,
    ) -> None:
        """Build the query.

        Args:
            copies: Each copy as the `step_id` of its step, the properties of its `schema_change`, and `operations`, a
                list of the `properties` of an operation and the `stored_position` of the operation that it copies.
            parents: The `child_id` and the `parent_id` of each edge from a new schema change to its parent.

        """
        super().__init__(**kwargs)
        self.params["application_id"] = application_id
        self.params["copies"] = [dict(copy) for copy in copies]
        self.params["parents"] = [dict(parent) for parent in parents]
        self.params["updated_at"] = updated_at
        self.params["updated_by"] = self.user_id
        self.params["applied_status"] = SchemaChangeApplicationStatus.APPLIED.value
        self.params["running_status"] = SchemaChangeApplicationStatus.RUNNING.value
        # Neo4j cannot change the start of an edge, so each edge to a migration record is created again and deleted.
        query = (
            """
        MATCH (application:%(application_label)s {uuid: $application_id})
        WHERE application.status = $running_status
        SET application.status = $applied_status,
            application.updated_at = $updated_at,
            application.updated_by = $updated_by
        WITH application
        CALL (application) {
            UNWIND $copies AS copy
            MATCH (application)-[:%(application_has_step)s]->(step:%(step_label)s {uuid: copy.step_id})
                <-[source_edge:%(schema_change_has_step)s]-(source:%(schema_change_label)s)
            CREATE (schema_change:%(schema_change_label)s)
            SET schema_change = copy.schema_change
            CREATE (schema_change)-[:%(schema_change_has_step)s]->(step)
            DELETE source_edge
            WITH copy, step, source, schema_change
            CALL (copy, step, source, schema_change) {
                UNWIND copy.operations AS copied
                CREATE (operation:%(operation_label)s)
                SET operation = copied.properties
                CREATE (schema_change)-[:%(has_operation)s]->(operation)
                WITH copied, operation, step, source
                MATCH (source)-[:%(has_operation)s]->(source_operation:%(operation_label)s)
                    -[link:%(caused_migration)s]->(record:%(migration_label)s)<-[:%(step_has_migration)s]-(step)
                WHERE source_operation.position = copied.stored_position
                CREATE (operation)-[:%(caused_migration)s {cause: link.cause}]->(record)
                DELETE link
            }
        }
        CALL () {
            UNWIND $parents AS parent_link
            MATCH (child:%(schema_change_label)s {uuid: parent_link.child_id})
            MATCH (parent:%(schema_change_label)s {uuid: parent_link.parent_id})
            CREATE (child)-[:%(has_parent)s]->(parent)
        }
        RETURN application.uuid AS application_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["application_id"]

    def get_data(self) -> bool:
        """Return whether the application was found with the status running."""
        return self.get_result() is not None


class MergeCompletionUndoQuery(Query):
    """Move steps of an application from the copies that a merge wrote back to the schema changes that the copies came from.

    For each step given, the query links the step to the schema change that it read, when that one is stored, moves
    each edge to a migration record of the step from an operation of the copy onto the operation of that schema
    change at the stored position given, and deletes the copy with its operations.
    """

    name = "schema-change-merge-completion-undo"
    type = QueryType.WRITE
    insert_return = False

    def __init__(self, application_id: str, steps: Sequence[Mapping[str, object]], **kwargs: Any) -> None:
        """Build the query.

        Args:
            steps: Each step as its `step_id`, the `copy_id` of the schema change that it is linked to, the
                `source_schema_change_id` of the schema change that it read, and `stored_positions`, the position in
                that schema change of the operation that each operation of the copy copies, by its position.

        """
        super().__init__(**kwargs)
        self.params["application_id"] = application_id
        self.params["steps"] = [dict(step) for step in steps]
        query = (
            """
        MATCH (application:%(application_label)s {uuid: $application_id})
        CALL (application) {
            UNWIND $steps AS moved
            MATCH (application)-[:%(application_has_step)s]->(step:%(step_label)s {uuid: moved.step_id})
                <-[copy_edge:%(schema_change_has_step)s]-(copy:%(schema_change_label)s {uuid: moved.copy_id})
            DELETE copy_edge
            WITH moved, step, copy
            CALL (moved, step, copy) {
                MATCH (source:%(schema_change_label)s {uuid: moved.source_schema_change_id})
                CREATE (source)-[:%(schema_change_has_step)s]->(step)
                WITH moved, step, copy, source
                MATCH (copy)-[:%(has_operation)s]->(copy_operation:%(operation_label)s)
                    -[link:%(caused_migration)s]->(record:%(migration_label)s)<-[:%(step_has_migration)s]-(step)
                MATCH (source)-[:%(has_operation)s]->(source_operation:%(operation_label)s)
                WHERE source_operation.position = moved.stored_positions[copy_operation.position]
                CREATE (source_operation)-[:%(caused_migration)s {cause: link.cause}]->(record)
            }
            CALL (copy) {
                MATCH (copy)-[:%(has_operation)s]->(copy_operation:%(operation_label)s)
                DETACH DELETE copy_operation
            }
            DETACH DELETE copy
        }
        RETURN application.uuid AS application_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["application_id"]


class MergeApplicationCloseQuery(Query):
    """Set the status and the error of an application, and close its steps and their migration records.

    A waiting step becomes not reached, and a running step failed with the error. A waiting migration record becomes
    cancelled, and a running one failed with the error added to its errors. With `rolled_back`, an applied step and
    an applied migration record become rolled back. Every other step and record is left as it is.
    """

    name = "schema-change-merge-application-close"
    type = QueryType.WRITE
    insert_return = False

    def __init__(
        self,
        application_id: str,
        status: SchemaChangeApplicationStatus,
        error: str,
        rolled_back: bool,
        updated_at: str,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        closed_step_statuses = [SchemaChangeStepStatus.WAITING, SchemaChangeStepStatus.RUNNING]
        closed_migration_statuses = [SchemaChangeMigrationStatus.WAITING, SchemaChangeMigrationStatus.RUNNING]
        if rolled_back:
            closed_step_statuses.append(SchemaChangeStepStatus.APPLIED)
            closed_migration_statuses.append(SchemaChangeMigrationStatus.APPLIED)
        self.params["application_id"] = application_id
        self.params["status"] = status.value
        self.params["error"] = error
        self.params["updated_at"] = updated_at
        self.params["updated_by"] = self.user_id
        self.params["closed_step_statuses"] = [step_status.value for step_status in closed_step_statuses]
        self.params["waiting_step_status"] = SchemaChangeStepStatus.WAITING.value
        self.params["running_step_status"] = SchemaChangeStepStatus.RUNNING.value
        self.params["not_reached_step_status"] = SchemaChangeStepStatus.NOT_REACHED.value
        self.params["failed_step_status"] = SchemaChangeStepStatus.FAILED.value
        self.params["rolled_back_step_status"] = SchemaChangeStepStatus.ROLLED_BACK.value
        self.params["closed_migration_statuses"] = [
            migration_status.value for migration_status in closed_migration_statuses
        ]
        self.params["waiting_migration_status"] = SchemaChangeMigrationStatus.WAITING.value
        self.params["running_migration_status"] = SchemaChangeMigrationStatus.RUNNING.value
        self.params["cancelled_migration_status"] = SchemaChangeMigrationStatus.CANCELLED.value
        self.params["failed_migration_status"] = SchemaChangeMigrationStatus.FAILED.value
        self.params["rolled_back_migration_status"] = SchemaChangeMigrationStatus.ROLLED_BACK.value
        # The steps are locked before their migration records, as in every statement that ends a step.
        query = (
            """
        MATCH (application:%(application_label)s {uuid: $application_id})
        SET application.status = $status,
            application.error = $error,
            application.updated_at = $updated_at,
            application.updated_by = $updated_by
        WITH application
        CALL (application) {
            MATCH (application)-[:%(application_has_step)s]->(step:%(step_label)s)
            WHERE step.status IN $closed_step_statuses
            WITH step, step.status = $running_step_status AS was_running
            SET step.status = CASE step.status
                    WHEN $waiting_step_status THEN $not_reached_step_status
                    WHEN $running_step_status THEN $failed_step_status
                    ELSE $rolled_back_step_status
                END,
                step.error = CASE WHEN was_running THEN $error ELSE step.error END,
                step.updated_at = $updated_at
        }
        CALL (application) {
            MATCH (application)-[:%(application_has_step)s]->(:%(step_label)s)
                -[:%(step_has_migration)s]->(record:%(migration_label)s)
            WHERE record.status IN $closed_migration_statuses
            WITH record, record.status = $running_migration_status AS was_running
            SET record.status = CASE record.status
                    WHEN $waiting_migration_status THEN $cancelled_migration_status
                    WHEN $running_migration_status THEN $failed_migration_status
                    ELSE $rolled_back_migration_status
                END,
                record.errors = CASE WHEN was_running THEN coalesce(record.errors, []) + $error ELSE record.errors END,
                record.updated_at = $updated_at
        }
        RETURN application.uuid AS application_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["application_id"]

    def get_data(self) -> bool:
        """Return whether the application was found."""
        return self.get_result() is not None


class OwnedSchemaChangeBranchUpdateQuery(Query):
    """Set the branch of some schema changes that an application owns, and end the ownership; the others are left as they are."""

    name = "schema-change-owned-branch-update"
    type = QueryType.WRITE
    insert_return = False
    insert_limit = False

    def __init__(self, application_id: str, schema_change_ids: Sequence[str], branch_name: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["application_id"] = application_id
        self.params["schema_change_ids"] = list(schema_change_ids)
        self.params["branch_name"] = branch_name
        query = (
            """
        MATCH (:%(application_label)s {uuid: $application_id})
            -[owned:%(application_has_schema_change)s]->(schema_change:%(schema_change_label)s)
        WHERE schema_change.uuid IN $schema_change_ids
        SET schema_change.branch = $branch_name
        DELETE owned
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)


class MergeApplicationDeleteQuery(Query):
    """Delete the applications of a scope for a branch that have one of the statuses given, with every record under them.

    In this order, each in batches that commit on their own: the migration and validation records of their steps, the
    validation records that hang from them, their steps, the operations of the schema changes that they own, those
    schema changes, then the applications. A deletion that stops part way leaves no record that the next run does not
    reach. It needs an auto-commit transaction.
    """

    name = "schema-change-merge-application-delete"
    type = QueryType.WRITE
    insert_return = False
    insert_limit = False

    def __init__(
        self,
        scope: ApplicationScope,
        branch_name: str,
        statuses: Collection[SchemaChangeApplicationStatus],
        batch_size: int,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["application_type"] = scope.application_type.value
        self.params["batch_size"] = batch_size
        self.params["statuses"] = [status.value for status in statuses]
        match_applications = """
        MATCH (application:%(application_label)s {%(branch_property)s: $branch_name})
        WHERE application.application_type = $application_type AND application.status IN $statuses
        """ % {**CYPHER_NAMES, "branch_property": scope.branch_property.value}
        query = """
        %(match_applications)s
        MATCH (application)-[:%(application_has_step)s]->(:%(step_label)s)
            -[:%(step_has_migration)s|%(step_has_validation)s]->(step_record)
        CALL (step_record) {
            DETACH DELETE step_record
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_step_records
        %(match_applications)s
        MATCH (application)-[:%(application_has_validation)s]->(validation:%(validation_label)s)
        CALL (validation) {
            DETACH DELETE validation
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_validations
        %(match_applications)s
        MATCH (application)-[:%(application_has_step)s]->(step:%(step_label)s)
        CALL (step) {
            DETACH DELETE step
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_steps
        %(delete_owned_schema_changes)s
        %(match_applications)s
        CALL (application) {
            DETACH DELETE application
        } IN TRANSACTIONS OF $batch_size ROWS
        RETURN count(*) AS nbr_deleted
        """ % {
            **CYPHER_NAMES,
            "match_applications": match_applications,
            "delete_owned_schema_changes": delete_owned_schema_changes(match_applications=match_applications),
        }
        self.add_to_query(query)
        self.return_labels = ["nbr_deleted"]

    def get_data(self) -> int:
        """Return the number of applications deleted."""
        result = self.get_result()
        if result is None:
            return 0
        return result.get_as_type(label="nbr_deleted", return_type=int)


@dataclass(frozen=True)
class MergeApplicationQueryResult:
    application: Mapping[str, CypherValue]
    steps: tuple[Mapping[str, CypherValue], ...]
    """The steps of the application, in no order."""


class MergeApplicationQuery(Query):
    """Return the most recent application of a scope for a branch, with its steps.

    With `merge_at`, only the application at that timestamp is read. With `not_before`, an application before that
    timestamp is left out.
    """

    name = "schema-change-merge-application"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(
        self,
        scope: ApplicationScope,
        branch_name: str,
        merge_at: str | None,
        not_before: str | None,
        *,
        include_steps: bool = True,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["application_type"] = scope.application_type.value
        self.add_to_query(
            """
        MATCH (application:%(application_label)s {%(branch_property)s: $branch_name})
        WHERE application.application_type = $application_type AND application.at IS NOT NULL
        """
            % {**CYPHER_NAMES, "branch_property": scope.branch_property.value}
        )
        if merge_at is not None:
            self.params["merge_at"] = merge_at
            self.add_to_query("AND application.at = $merge_at")
        if not_before is not None:
            self.params["not_before"] = not_before
            self.add_to_query("AND application.at >= $not_before")
        self.add_to_query("WITH application ORDER BY application.at DESC, application.uuid DESC LIMIT 1")
        if include_steps:
            self.add_to_query(
                """
                CALL (application) {
                    MATCH (application)-[:%(application_has_step)s]->(step:%(step_label)s)
                    RETURN collect(step {.*}) AS steps
                }
                RETURN application {.*} AS application_record, steps
                """
                % CYPHER_NAMES
            )
        else:
            self.add_to_query("RETURN application {.*} AS application_record, [] AS steps")
        self.return_labels = ["application_record", "steps"]

    def get_data(self) -> MergeApplicationQueryResult | None:
        result = self.get_result()
        if result is None:
            return None
        return MergeApplicationQueryResult(
            application=_record_properties(value=result.get(label="application_record"), label="application_record"),
            steps=tuple(_record_properties(value=step, label="steps") for step in result.get_list(label="steps")),
        )


class MergeStepFailedMigrationQuery(Query):
    """Return the first migration record of a step, by position, whose status is one of those given."""

    name = "schema-change-merge-step-failed-migration"
    type = QueryType.READ
    insert_return = False

    def __init__(self, step_id: str, statuses: Sequence[SchemaChangeMigrationStatus], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.limit = 1
        self.params["step_id"] = step_id
        self.params["statuses"] = [status.value for status in statuses]
        query = (
            """
        MATCH (:%(step_label)s {uuid: $step_id})-[:%(step_has_migration)s]->(record:%(migration_label)s)
        WHERE record.status IN $statuses AND record.position IS NOT NULL
        RETURN record {.*} AS migration_record
        ORDER BY record.position
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["migration_record"]

    def get_data(self) -> Mapping[str, CypherValue] | None:
        result = self.get_result()
        if result is None:
            return None
        return _record_properties(value=result.get(label="migration_record"), label="migration_record")


@dataclass(frozen=True)
class CreatedMergeApplication:
    application_id: str
    step_ids: tuple[str, ...]
    """The ID of each step, in the order of the steps given."""


@dataclass(frozen=True)
class SchemaChangeCopy:
    """The schema change that the default branch gets for one applied step of a merge.

    Raises:
        ValueError: When the copy holds no operation, or not one stored position for each operation.

    """

    step_id: str
    version: int
    operations: tuple[SchemaOperation, ...]
    """The operations that the step applied, in the names of the default branch."""

    operation_positions: tuple[int, ...]
    """The stored position, in the schema change that the step read, of each operation of `operations`."""

    def __post_init__(self) -> None:
        if not self.operations:
            raise ValueError("The copy of a schema change needs at least one operation")
        if len(self.operation_positions) != len(self.operations):
            raise ValueError("The copy of a schema change needs one stored position for each operation")


@dataclass(frozen=True)
class MergeApplicationRecord:
    application: SchemaChangeApplication
    steps: tuple[SchemaChangeStep, ...]
    """The steps of the application, in the order of their position."""

    @property
    def step_timestamps(self) -> tuple[Timestamp, ...]:
        """The timestamp of each step that started, in the order of the steps."""
        return tuple(Timestamp(step.at) for step in self.steps if step.at is not None)


@dataclass(frozen=True)
class _StepLink:
    step: SchemaChangeStep
    schema_change: SchemaChange | None
    nbr_operations: int


class MergeApplicationRepository(MergeApplicationStore):
    """The writes and the reads of the applications of one scope: their steps, their validation records and their copies.

    The ID of each record is its `uuid`, which is time-ordered. Each write is one statement; outside a transaction,
    a write that Neo4j rejects with a transient error runs again.
    """

    def __init__(self, db: InfrahubDatabase, serializer: SchemaChangeRecordSerializer, scope: ApplicationScope) -> None:
        self.db = db
        self.serializer = serializer
        self.scope = scope

    def _error_to_store(self, outcome: ValidationOutcome) -> str | None:
        return outcome.error if self.scope.stores_validation_errors else None

    async def _write(self, query: Query) -> None:
        if self.db.is_transaction:
            # A failed statement aborts the caller's transaction, so only the caller that owns it can run it again.
            await query.execute(db=self.db)
            return
        await self._write_with_retry(query=query)

    @retry_db_transaction(name="schema_change_merge_record_write")
    async def _write_with_retry(self, query: Query) -> None:
        await query.execute(db=self.db)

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
        """Create the running application of a merge or a rebase at `at`, with one step for each planned step, in their order.

        A step that applies no operation is stored as skipped, and every other step as waiting. Each step is linked
        to the schema change that it reads, and stores the operations that it leaves out.

        A schema change with no version is not stored yet: it is created with its operations, and the application owns
        it.

        Args:
            target_branch: The branch that the operation writes: the default branch for a merge, the rebased branch
                for a rebase.
            source_branch: The branch whose changes the operation brings in: the merged branch for a merge, the default
                branch for a rebase.
            branched_from: The `branched_from` of the branch of the user before the operation; only the application of
                a rebase stores it.

        Raises:
            QueryError: When the schema change of a step has a version and is not stored; nothing is created.

        """
        created_at = Timestamp().to_string()
        application = SchemaChangeApplication(
            uuid=str(UUIDT()),
            target_branch=target_branch,
            application_type=self.scope.application_type,
            source_branch=source_branch,
            branched_from=branched_from.to_string() if self.scope.stores_branched_from else None,
            status=SchemaChangeApplicationStatus.RUNNING,
            at=at.to_string(),
            created_at=created_at,
            created_by=user_id,
            updated_at=created_at,
            updated_by=user_id,
        )
        records = [
            SchemaChangeStep(
                uuid=str(UUIDT()),
                position=position,
                direction=step.direction,
                status=SchemaChangeStepStatus.WAITING if step.operations else SchemaChangeStepStatus.SKIPPED,
                summary=step.schema_change.summary,
                source_schema_change_id=step.schema_change.schema_change_id,
                left_out_operations=tuple(
                    StoredLeftOutOperation(
                        position=left_out.position, operation=left_out.operation, reason=left_out.reason
                    )
                    for left_out in step.left_out
                ),
                created_at=created_at,
                updated_at=created_at,
            )
            for position, step in enumerate(steps)
        ]
        stored_steps: list[StoredSchemaChangeStepParameter] = []
        owned_steps: list[OwnedSchemaChangeStepParameter] = []
        for step, record in zip(steps, records, strict=True):
            properties = self.serializer.step_to_properties(record=record)
            if step.schema_change.version is None:
                is_default_branch_change = step.direction is SchemaChangeStepDirection.DEFAULT_ON_BRANCH
                owned_steps.append(
                    self._owned_step_parameter(
                        step_properties=properties,
                        schema_change=step.schema_change,
                        branch=source_branch if is_default_branch_change else target_branch,
                        updated_at=created_at,
                    )
                )
            else:
                stored_steps.append(
                    StoredSchemaChangeStepParameter(
                        properties=properties, schema_change_id=step.schema_change.schema_change_id
                    )
                )
        query = MergeApplicationCreateQuery(
            application_properties=self.serializer.application_to_properties(record=application),
            stored_steps=stored_steps,
            owned_steps=owned_steps,
        )
        await self._write(query=query)
        return CreatedMergeApplication(
            application_id=application.uuid, step_ids=tuple(record.uuid for record in records)
        )

    def _owned_step_parameter(
        self, *, step_properties: RecordProperties, schema_change: StoredSchemaChange, branch: str, updated_at: str
    ) -> OwnedSchemaChangeStepParameter:
        """Return a step with the records of its schema change, created and applied when its branch got its operations."""
        applied_at = schema_change.applied_at.to_string()
        record = SchemaChange(
            uuid=schema_change.schema_change_id,
            branch=branch,
            status=SchemaChangeStatus.APPLIED,
            source=schema_change.source,
            summary=schema_change.summary,
            format_version=SCHEMA_OPERATION_FORMAT_VERSION,
            created_at=applied_at,
            created_by=SYSTEM_USER_ID,
            updated_at=updated_at,
            updated_by=SYSTEM_USER_ID,
            applied_at=applied_at,
        )
        return OwnedSchemaChangeStepParameter(
            properties=step_properties,
            schema_change=self.serializer.owned_schema_change_to_properties(record=record),
            operations=[
                self.serializer.operation_to_properties(
                    record=self.serializer.operation_to_record(
                        uuid=str(UUIDT()),
                        position=position,
                        operation=operation,
                        created_at=applied_at,
                        created_by=SYSTEM_USER_ID,
                    )
                )
                for position, operation in enumerate(schema_change.operations)
            ],
        )

    async def give_built_schema_changes_to_branch(
        self, *, application_id: str, schema_change_ids: Sequence[str], branch: str
    ) -> None:
        """Set the branch of some schema changes that an application owns; the application does not own them any more.

        A schema change of `schema_change_ids` that the application does not own is left as it is.
        """
        if schema_change_ids:
            await self._write(
                query=OwnedSchemaChangeBranchUpdateQuery(
                    application_id=application_id, schema_change_ids=schema_change_ids, branch_name=branch
                )
            )

    async def mark_step_running(self, *, step_id: str, at: Timestamp) -> bool:
        """Set a step of an application to running, with `at` as the timestamp of its graph writes.

        Returns:
            Whether the step was set to running; False when it is not stored or its application is not running.

        """
        query = MergeStepStatusUpdateQuery(
            step_id=step_id,
            status=SchemaChangeStepStatus.RUNNING,
            at=at.to_string(),
            updated_at=Timestamp().to_string(),
        )
        await self._write(query=query)
        return query.get_data()

    async def mark_step_applied(self, *, step_id: str) -> bool:
        """Set a step of an application to applied.

        Returns:
            Whether the step was set to applied; False when it is not stored or its application is not running.

        """
        query = MergeStepStatusUpdateQuery(
            step_id=step_id, status=SchemaChangeStepStatus.APPLIED, at=None, updated_at=Timestamp().to_string()
        )
        await self._write(query=query)
        return query.get_data()

    async def create_step_validation_records(self, *, validations: Mapping[str, Sequence[ValidationOutcome]]) -> None:
        """Create one validation record under each step for each of its outcomes, with the index of the outcome as its position.

        Each record is linked to the stored operation of each of its causes, among the operations of the schema change
        of the step.

        Args:
            validations: The outcomes of each step, by the ID of the step. A step with no outcome gets no record.

        Raises:
            QueryError: When none of the steps that have an outcome is stored.

        """
        created_at = Timestamp().to_string()
        steps = [
            ApplicationStepValidationsParameter(
                step_id=step_id,
                validations=[
                    self.serializer.validation_to_create_parameter(
                        record=build_validation_record(
                            position=position,
                            outcome=outcome,
                            created_at=created_at,
                            error=self._error_to_store(outcome),
                        ),
                        causes=outcome.causes,
                    )
                    for position, outcome in enumerate(outcomes)
                ],
            )
            for step_id, outcomes in validations.items()
            if outcomes
        ]
        if steps:
            await self._write(query=ApplicationStepValidationCreateQuery(steps=steps))

    async def create_final_validation_records(
        self, *, application_id: str, validations: Sequence[ValidationOutcome]
    ) -> None:
        """Create one validation record under an application for each outcome, in their order.

        The positions continue after those of the records that the application already has. No record is linked to an
        operation, whatever causes its outcome holds.

        Raises:
            QueryError: When the application is not stored.

        """
        if not validations:
            return

        created_at = Timestamp().to_string()
        query = MergeFinalValidationCreateQuery(
            application_id=application_id,
            validations=[
                self.serializer.validation_to_properties(
                    record=build_validation_record(
                        position=position, outcome=outcome, created_at=created_at, error=self._error_to_store(outcome)
                    )
                )
                for position, outcome in enumerate(validations)
            ],
        )
        await self._write(query=query)

    async def complete_merge_application(
        self,
        *,
        application_id: str,
        default_branch: str,
        copies: Sequence[SchemaChangeCopy],
        parent_id: str | None,
        user_id: str,
    ) -> bool:
        """Set the application of a merge to applied, and write the copies of its applied steps on the default branch, in one statement.

        Each copy is an applied schema change of the default branch with the operations given, numbered from 0, and
        a summary built from them. It takes the timestamp of its step as the time it was created and applied, and
        the source of the schema change that the step read. The step moves from that schema change to the copy, and
        each link to a migration record of the step moves from the operation at a stored position to the operation
        of the copy that copies it. A step with no copy stays linked to the schema change that it read.

        Args:
            copies: The copies in the order of their versions.
            parent_id: The schema change that the first copy follows; each next copy follows the copy before it.

        Returns:
            Whether the application was set to applied; False, with nothing written, when it is not stored or not
            running.

        Raises:
            ValueError: When the step of a copy is not an applied step of the application that applied a schema
                change of the merged branch and is linked to it; nothing is written.

        """
        links = {link.step.uuid: link for link in await self._read_step_links(application_id=application_id)}
        if not links:
            return False

        updated_at = Timestamp().to_string()
        copy_parameters: list[dict[str, object]] = []
        parents: list[dict[str, str]] = []
        for copy in copies:
            link = links.get(copy.step_id)
            if (
                link is None
                or link.schema_change is None
                or link.schema_change.uuid != link.step.source_schema_change_id
                or link.step.direction != SchemaChangeStepDirection.BRANCH_ON_DEFAULT
                or link.step.status != SchemaChangeStepStatus.APPLIED
                or link.step.at is None
            ):
                raise ValueError(
                    f"The step {copy.step_id} of a copy is not an applied step of the application {application_id} "
                    "that applied a schema change of the merged branch"
                )
            schema_change = SchemaChange(
                uuid=str(UUIDT()),
                branch=default_branch,
                status=SchemaChangeStatus.APPLIED,
                source=link.schema_change.source,
                summary=build_schema_change_summary(operations=copy.operations),
                format_version=SCHEMA_OPERATION_FORMAT_VERSION,
                created_at=link.step.at,
                created_by=user_id,
                updated_at=updated_at,
                updated_by=user_id,
                version=copy.version,
                applied_at=link.step.at,
            )
            if parent_id is not None:
                parents.append({"child_id": schema_change.uuid, "parent_id": parent_id})
            parent_id = schema_change.uuid
            copy_parameters.append(
                {
                    "step_id": copy.step_id,
                    "schema_change": self.serializer.schema_change_to_properties(record=schema_change),
                    "operations": [
                        {
                            "stored_position": stored_position,
                            "properties": self.serializer.operation_to_properties(
                                record=self.serializer.operation_to_record(
                                    uuid=str(UUIDT()),
                                    position=position,
                                    operation=operation,
                                    created_at=link.step.at,
                                    created_by=user_id,
                                )
                            ),
                        }
                        for position, (operation, stored_position) in enumerate(
                            zip(copy.operations, copy.operation_positions, strict=True)
                        )
                    ],
                }
            )

        query = MergeApplicationCompleteQuery(
            application_id=application_id,
            copies=copy_parameters,
            parents=parents,
            updated_at=updated_at,
            user_id=user_id,
        )
        await self._write(query=query)
        return query.get_data()

    async def _read_step_links(self, application_id: str) -> list[_StepLink]:
        query = MergeStepLinkQuery(application_id=application_id)
        await query.execute(db=self.db)
        return [
            _StepLink(
                step=self.serializer.step_from_properties(properties=row.step),
                schema_change=self.serializer.schema_change_from_properties(properties=row.schema_change)
                if row.schema_change is not None
                else None,
                nbr_operations=row.nbr_operations,
            )
            for row in query.get_data()
        ]

    async def close_merge_application(
        self, *, application_id: str, status: SchemaChangeApplicationStatus, error: str, user_id: str
    ) -> bool:
        """Set the application of a merge to refused, failed or rolled back with its error, and close its steps and their migration records.

        A waiting step becomes not reached, and a running step failed with the error. A waiting migration record
        becomes cancelled, and a running one failed with the error added to its errors. With `rolled_back`, an
        applied step and an applied migration record become rolled back; with the other statuses they stay applied,
        because the graph still holds what they wrote. A skipped step stays skipped.

        Returns:
            Whether the application was closed; False when it is not stored.

        Raises:
            ValueError: When `status` is not refused, failed or rolled back.

        """
        if status not in CLOSED_MERGE_STATUSES:
            raise ValueError(f"A merge application cannot be closed with the status {status.value}")

        query = MergeApplicationCloseQuery(
            application_id=application_id,
            status=status,
            error=error,
            rolled_back=status == SchemaChangeApplicationStatus.ROLLED_BACK,
            updated_at=Timestamp().to_string(),
            user_id=user_id,
        )
        await self._write(query=query)
        return query.get_data()

    async def undo_merge_completion(self, *, application_id: str) -> bool:
        """Delete the copies that the completion of a merge wrote, and move its steps and their links back.

        Each step that is linked to a copy is linked again to the schema change that it read, and each link to one
        of its migration records moves from the operation of the copy back to the stored position that the operation
        was copied from. The status of the application and of its steps is left as it is. Running it again changes
        nothing.

        Returns:
            Whether the application is stored.

        Raises:
            ValueError: When the operations that a step left out cannot be read.

        """
        links = await self._read_step_links(application_id=application_id)
        if not links:
            return False

        moved_steps = [
            {
                "step_id": link.step.uuid,
                "copy_id": link.schema_change.uuid,
                "source_schema_change_id": link.step.source_schema_change_id,
                "stored_positions": self._stored_positions(step=link.step, nbr_applied=link.nbr_operations),
            }
            for link in links
            if link.schema_change is not None and link.schema_change.uuid != link.step.source_schema_change_id
        ]
        if moved_steps:
            await self._write(query=MergeCompletionUndoQuery(application_id=application_id, steps=moved_steps))
        return True

    def _stored_positions(self, step: SchemaChangeStep, nbr_applied: int) -> list[int]:
        """Return the stored position of each operation that a step applied: the positions from 0 without those it left out."""
        left_out = {entry.position for entry in step.left_out_operations}
        return [position for position in range(nbr_applied + len(left_out)) if position not in left_out]

    async def delete_unapplied_merge_applications(self, *, branch: str, batch_size: int) -> int:
        """Delete the applications of the scope for a branch that are not applied, with their steps and every record under them.

        An applied one is kept. The deletion must run outside a transaction, because it commits each
        batch of `batch_size` records on its own; a transient error runs it again, and the run deletes what the
        batches already committed did not.

        Returns:
            The number of applications deleted.

        """
        return await self._delete_applications(branch=branch, statuses=UNAPPLIED_STATUSES, batch_size=batch_size)

    async def delete_merge_applications(self, *, branch: str, batch_size: int) -> int:
        """Delete every application of the scope for a branch, whatever its status, with their steps and every record under them.

        The applications of another type are kept, such as the loads of a branch whose rebase is deleted. The deletion
        must run outside a transaction, because it commits each batch of `batch_size` records on its own.

        Returns:
            The number of applications deleted.

        """
        return await self._delete_applications(
            branch=branch, statuses=frozenset(SchemaChangeApplicationStatus), batch_size=batch_size
        )

    async def _delete_applications(
        self, *, branch: str, statuses: Collection[SchemaChangeApplicationStatus], batch_size: int
    ) -> int:
        query = MergeApplicationDeleteQuery(
            scope=self.scope, branch_name=branch, statuses=statuses, batch_size=batch_size
        )
        await self._write(query=query)
        return query.get_data()

    async def get_merge_application(self, *, branch: str, merge_at: Timestamp) -> MergeApplicationRecord | None:
        """Return the application of the merge of a branch whose timestamp is `merge_at`, with its steps, or none."""
        return await self._read_application(
            query=MergeApplicationQuery(
                scope=self.scope, branch_name=branch, merge_at=merge_at.to_string(), not_before=None
            )
        )

    async def get_latest_merge_summary(self, *, branch: str) -> SchemaChangeApplication | None:
        """Read the latest merge without loading its steps."""
        query = MergeApplicationQuery(
            scope=self.scope,
            branch_name=branch,
            merge_at=None,
            not_before=await self._created_at_of_branch(branch),
            include_steps=False,
        )
        await query.execute(db=self.db)
        stored = query.get_data()
        return self.serializer.application_from_properties(properties=stored.application) if stored else None

    async def get_latest_merge_application(self, *, branch: str) -> MergeApplicationRecord | None:
        """Return the application of the most recent merge of a branch, whatever its status, with its steps, or none.

        While a branch with this name exists, a merge from before the branch was created is left out: it is the merge
        of an earlier branch with the same name. A branch that is being deleted counts as no branch.
        """
        return await self._read_application(
            query=MergeApplicationQuery(
                scope=self.scope,
                branch_name=branch,
                merge_at=None,
                not_before=await self._created_at_of_branch(branch),
            )
        )

    async def _created_at_of_branch(self, name: str) -> str | None:
        try:
            branch = await Branch.get_by_name(db=self.db, name=name)
        except BranchNotFoundError:
            return None
        return branch.get_created_at()

    async def _read_application(self, query: MergeApplicationQuery) -> MergeApplicationRecord | None:
        await query.execute(db=self.db)
        stored = query.get_data()
        if stored is None:
            return None
        return MergeApplicationRecord(
            application=self.serializer.application_from_properties(properties=stored.application),
            steps=tuple(
                sorted(
                    (self.serializer.step_from_properties(properties=step) for step in stored.steps),
                    key=lambda step: step.position,
                )
            ),
        )

    async def get_failed_migration(self, *, step_id: str) -> SchemaChangeMigration | None:
        """Return the first migration record of a step, by position, that is failed or running, or none.

        A failed record is a migration that returned errors, and a running one a migration that raised.
        """
        query = MergeStepFailedMigrationQuery(step_id=step_id, statuses=FAILED_MIGRATION_STATUSES)
        await query.execute(db=self.db)
        properties = query.get_data()
        if properties is None:
            return None
        return self.serializer.migration_from_properties(properties=properties)
