from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from infrahub_sdk.uuidt import UUIDT

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import NULL_VALUE, SYSTEM_USER_ID
from infrahub.core.models import SchemaBranchHash
from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.constants import SCHEMA_OPERATION_FORMAT_VERSION
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeMigrationStatus,
    SchemaChangeSource,
    SchemaChangeStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
)
from infrahub.core.schema_change.impact_repository import build_running_staged_impact
from infrahub.core.schema_change.models import (
    SchemaChange,
    SchemaChangeApplication,
    SchemaChangeMigration,
    SchemaChangeStep,
)
from infrahub.core.schema_change.operations import build_schema_change_summary
from infrahub.core.schema_change.replay.planner import StoredSchemaChange
from infrahub.core.timestamp import Timestamp
from infrahub.database import retry_db_transaction
from infrahub.exceptions import BranchNotFoundError

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

    from infrahub.core.models import SchemaUpdateMigrationInfo
    from infrahub.core.query import CypherValue
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.record_serializer import (
        MigrationCreateParameter,
        RecordProperties,
        SchemaChangeRecordSerializer,
    )
    from infrahub.database import InfrahubDatabase


_MIGRATION_CLOSING_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        "applied_migration_status": SchemaChangeMigrationStatus.APPLIED.value,
        "rolled_back_migration_status": SchemaChangeMigrationStatus.ROLLED_BACK.value,
        "waiting_migration_status": SchemaChangeMigrationStatus.WAITING.value,
        "cancelled_migration_status": SchemaChangeMigrationStatus.CANCELLED.value,
        "running_migration_status": SchemaChangeMigrationStatus.RUNNING.value,
        "failed_migration_status": SchemaChangeMigrationStatus.FAILED.value,
    }
)
"""The statuses that the subquery that closes the migration records of a step reads as parameters."""

_CLOSE_MIGRATION_RECORDS_SUBQUERY = (
    """
        CALL (step) {
            MATCH (step)-[:%(step_has_migration)s]->(record:%(migration_label)s)
            WHERE record.status IN [$applied_migration_status, $waiting_migration_status, $running_migration_status]
            WITH record, record.status = $running_migration_status AS was_running
            SET record.status = CASE record.status
                    WHEN $applied_migration_status THEN $rolled_back_migration_status
                    WHEN $waiting_migration_status THEN $cancelled_migration_status
                    ELSE $failed_migration_status
                END,
                record.errors = CASE WHEN was_running THEN coalesce(record.errors, []) + $error ELSE record.errors END,
                record.updated_at = $updated_at
        }
        """
    % CYPHER_NAMES
)
"""Closes the migration records of the step bound to `step`.

An applied record becomes rolled back, a waiting one cancelled, and a running one failed with `$error` added to its
errors; a failed one stays failed. It reads `$error`, `$updated_at` and the migration statuses as parameters.
"""


def _delete_impact_subquery(schema_change: str) -> str:
    """Return the subquery that deletes the impact of the schema change bound to this variable, with its steps and their records.

    The impact is written before its steps are matched, because a statement that changes the impact holds its lock
    until it commits and only a match after that wait reads the steps it created.
    """
    return """
        CALL (%(schema_change)s) {
            MATCH (%(schema_change)s)<-[:%(impact_has_schema_change)s]-(impact:%(impact_label)s)
            SET impact._write_lock = true
            REMOVE impact._write_lock
            WITH impact
            CALL (impact) {
                MATCH (impact)-[:%(impact_has_step)s]->(impact_step:%(step_label)s)
                CALL (impact_step) {
                    MATCH (impact_step)-[:%(step_has_migration)s|%(step_has_validation)s]->(impact_record)
                    DETACH DELETE impact_record
                }
                DETACH DELETE impact_step
            }
            DETACH DELETE impact
        }
        """ % {**CYPHER_NAMES, "schema_change": schema_change}


class SchemaChangeCreateQuery(Query):
    """Create a schema change, its operations, and one application with the one step that applies the schema change."""

    name = "schema-change-create"
    type = QueryType.WRITE
    insert_return = False

    def __init__(
        self,
        schema_change_properties: RecordProperties,
        operation_properties: Sequence[RecordProperties],
        application_properties: RecordProperties,
        step_properties: RecordProperties,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params["schema_change"] = schema_change_properties
        self.params["operations"] = list(operation_properties)
        self.params["application"] = application_properties
        self.params["step"] = step_properties

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        query = (
            """
        CREATE (schema_change:%(schema_change_label)s $schema_change)
        CREATE (application:%(application_label)s $application)
        CREATE (step:%(step_label)s $step)
        CREATE (schema_change)-[:%(schema_change_has_step)s]->(step)
        CREATE (application)-[:%(application_has_step)s]->(step)
        WITH schema_change
        CALL (schema_change) {
            UNWIND $operations AS operation
            CREATE (stored_operation:%(operation_label)s)
            SET stored_operation = operation
            CREATE (schema_change)-[:%(has_operation)s]->(stored_operation)
        }
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)


class SchemaChangeMigrationCreateQuery(Query):
    """Create the migration records of a step, and an edge from each stored operation that caused one.

    The operations are those of the schema change of the step. A cause whose operation position that schema change
    does not hold creates no edge, and the record is created without it.
    """

    name = "schema-change-migration-create"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = True

    def __init__(self, step_id: str, migrations: Sequence[MigrationCreateParameter], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["step_id"] = step_id
        self.params["migrations"] = list(migrations)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        # A subquery that returns nothing keeps the outer row when a cause matches no operation, and the operations are
        # collected once because `position` has no index.
        query = (
            """
        MATCH (step:%(step_label)s {uuid: $step_id})
        OPTIONAL MATCH (step)<-[:%(schema_change_has_step)s]-(:%(schema_change_label)s)
            -[:%(has_operation)s]->(stored_operation:%(operation_label)s)
        WITH step, collect(stored_operation) AS operations
        CALL (step, operations) {
            UNWIND $migrations AS migration
            CREATE (record:%(migration_label)s)
            SET record = migration.properties
            CREATE (step)-[:%(step_has_migration)s]->(record)
            WITH operations, record, migration
            UNWIND migration.causes AS migration_cause
            UNWIND [operation IN operations WHERE operation.position = migration_cause.operation_position] AS operation
            CREATE (operation)-[:%(caused_migration)s {cause: migration_cause.cause}]->(record)
        }
        RETURN step.uuid AS step_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["step_id"]


class SchemaChangeMigrationStatusUpdateQuery(Query):
    """Set the status, the result and the errors of the migration records of a step at the positions given."""

    name = "schema-change-migration-status-update"
    type = QueryType.WRITE
    insert_return = False

    def __init__(
        self,
        step_id: str,
        positions: Sequence[int],
        status: SchemaChangeMigrationStatus,
        nbr_migrations_executed: int | None,
        errors: Sequence[str],
        updated_at: str,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params["step_id"] = step_id
        self.params["positions"] = list(positions)
        self.params["status"] = status.value
        self.params["nbr_migrations_executed"] = nbr_migrations_executed
        self.params["errors"] = list(errors)
        self.params["updated_at"] = updated_at

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        query = (
            """
        MATCH (:%(step_label)s {uuid: $step_id})-[:%(step_has_migration)s]->(record:%(migration_label)s)
        WHERE record.position IN $positions
        SET record.status = $status,
            record.nbr_migrations_executed = $nbr_migrations_executed,
            record.errors = $errors,
            record.updated_at = $updated_at
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)


class SchemaChangeMarkAppliedQuery(Query):
    """Set a schema change, the step of a load and its application to applied, with the version, the time and the parent."""

    name = "schema-change-mark-applied"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(
        self,
        schema_change_id: str,
        step_id: str,
        version: int,
        parent_id: str | None,
        applied_at: str,
        updated_at: str,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.parent_id = parent_id
        self.params["schema_change_id"] = schema_change_id
        self.params["step_id"] = step_id
        self.params["parent_id"] = parent_id
        self.params["version"] = version
        self.params["applied_at"] = applied_at
        self.params["updated_at"] = updated_at
        self.params["updated_by"] = self.user_id
        self.params["schema_change_status"] = SchemaChangeStatus.APPLIED.value
        self.params["application_status"] = SchemaChangeApplicationStatus.APPLIED.value
        self.params["step_status"] = SchemaChangeStepStatus.APPLIED.value

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.add_to_query(
            """
            MATCH (schema_change:%(schema_change_label)s {uuid: $schema_change_id})
                -[:%(schema_change_has_step)s]->(step:%(step_label)s {uuid: $step_id})
                <-[:%(application_has_step)s]-(application:%(application_label)s)
            """
            % CYPHER_NAMES
        )
        if self.parent_id is not None:
            self.add_to_query("MATCH (parent:%(schema_change_label)s {uuid: $parent_id})" % CYPHER_NAMES)
        self.add_to_query(
            """
            SET schema_change.status = $schema_change_status,
                schema_change.version = $version,
                schema_change.applied_at = $applied_at,
                schema_change.updated_at = $updated_at,
                schema_change.updated_by = $updated_by,
                application.status = $application_status,
                application.updated_at = $updated_at,
                application.updated_by = $updated_by,
                step.status = $step_status,
                step.updated_at = $updated_at
            """
        )
        if self.parent_id is not None:
            self.add_to_query("CREATE (schema_change)-[:%(has_parent)s]->(parent)" % CYPHER_NAMES)
        self.add_to_query("RETURN schema_change.uuid AS schema_change_id")
        self.return_labels = ["schema_change_id"]

    def get_data(self) -> bool:
        """Return whether the schema change was set to applied."""
        return self.get_result() is not None


class SchemaChangeMarkFailedQuery(Query):
    """Set a schema change, the step of a load and its application to failed, with the error on the step and the application.

    The migration records of the step are closed: an applied one becomes rolled back, a waiting one cancelled, and a
    running one failed with the error added to its errors; a failed one stays failed. A schema change, a step or an
    application that is not stored gives no row.
    """

    name = "schema-change-mark-failed"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(
        self,
        schema_change_id: str,
        step_id: str,
        error: str,
        updated_at: str,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params["schema_change_id"] = schema_change_id
        self.params["step_id"] = step_id
        self.params["error"] = error
        self.params["updated_at"] = updated_at
        self.params["updated_by"] = self.user_id
        self.params["schema_change_status"] = SchemaChangeStatus.FAILED.value
        self.params["application_status"] = SchemaChangeApplicationStatus.FAILED.value
        self.params["step_status"] = SchemaChangeStepStatus.FAILED.value
        self.params.update(_MIGRATION_CLOSING_PARAMS)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.add_to_query(
            """
        MATCH (schema_change:%(schema_change_label)s {uuid: $schema_change_id})
            -[:%(schema_change_has_step)s]->(step:%(step_label)s {uuid: $step_id})
            <-[:%(application_has_step)s]-(application:%(application_label)s)
        """
            % CYPHER_NAMES
        )
        self.add_to_query(
            """
        SET schema_change.status = $schema_change_status,
            schema_change.updated_at = $updated_at,
            schema_change.updated_by = $updated_by,
            application.status = $application_status,
            application.error = $error,
            application.updated_at = $updated_at,
            application.updated_by = $updated_by,
            step.status = $step_status,
            step.error = $error,
            step.updated_at = $updated_at
        WITH schema_change, step
        """
        )
        self.add_to_query(_CLOSE_MIGRATION_RECORDS_SUBQUERY)
        self.add_to_query("RETURN schema_change.uuid AS schema_change_id")
        self.return_labels = ["schema_change_id"]

    def get_data(self) -> bool:
        """Return whether the schema change was set to failed."""
        return self.get_result() is not None


@dataclass(frozen=True)
class SchemaChangeVersionQueryResult:
    schema_change_id: str
    version: int


class SchemaChangeHighestVersionQuery(Query):
    """Return the applied schema change with the highest version on a branch."""

    name = "schema-change-highest-version"
    type = QueryType.READ
    insert_return = False

    def __init__(self, branch_name: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.limit = 1
        self.params["branch_name"] = branch_name
        self.params["applied_status"] = SchemaChangeStatus.APPLIED.value

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        query = (
            """
        MATCH (schema_change:%(schema_change_label)s {branch: $branch_name, status: $applied_status})
        RETURN schema_change.uuid AS schema_change_id, schema_change.version AS version
        ORDER BY schema_change.version DESC, schema_change.uuid
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change_id", "version"]

    def get_data(self) -> SchemaChangeVersionQueryResult | None:
        result = self.get_result()
        if result is None:
            return None
        return SchemaChangeVersionQueryResult(
            schema_change_id=result.get_as_type(label="schema_change_id", return_type=str),
            version=result.get_as_type(label="version", return_type=int),
        )


class SchemaChangeHighestVersionAtQuery(Query):
    """Return the applied schema change with the highest version on a branch, among those applied at or before a time."""

    name = "schema-change-highest-version-at"
    type = QueryType.READ
    insert_return = False

    def __init__(self, branch_name: str, applied_at_or_before: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.limit = 1
        self.params["branch_name"] = branch_name
        self.params["applied_at_or_before"] = applied_at_or_before
        self.params["applied_status"] = SchemaChangeStatus.APPLIED.value

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        query = (
            """
        MATCH (schema_change:%(schema_change_label)s {branch: $branch_name, status: $applied_status})
        WHERE schema_change.applied_at <= $applied_at_or_before
        RETURN schema_change.uuid AS schema_change_id, schema_change.version AS version
        ORDER BY schema_change.version DESC, schema_change.uuid
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change_id", "version"]

    def get_data(self) -> SchemaChangeVersionQueryResult | None:
        result = self.get_result()
        if result is None:
            return None
        return SchemaChangeVersionQueryResult(
            schema_change_id=result.get_as_type(label="schema_change_id", return_type=str),
            version=result.get_as_type(label="version", return_type=int),
        )


class SchemaChangeDeleteByBranchQuery(Query):
    """Delete the schema change records of a branch: what it loaded, its merges that were not applied, and its impacts.

    In this order, each in batches that commit on their own:

    1. the applications of the schema changes of the branch whose `branch` is the branch, which are its loads: the
       migration and validation records of their steps, then each application with its steps;
    2. the applications whose `source_branch` is the branch and whose status is not applied: the records of their
       steps, the validation records that hang from them, their steps, then the applications;
    3. the impacts of the branch: the records of their steps, their steps, then the impacts;
    4. the operations of the schema changes of the branch, then the schema changes.

    An applied application whose `source_branch` is the branch is kept with its steps; a step of it that is linked to
    a schema change of the branch loses that edge. A deletion that stops part way leaves no record that the next run
    does not reach, and running it again deletes the rest. It needs an auto-commit transaction.
    """

    name = "schema-change-delete-by-branch"
    type = QueryType.WRITE
    insert_return = False
    insert_limit = False

    def __init__(self, branch_name: str, batch_size: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["batch_size"] = batch_size
        self.params["applied_application_status"] = SchemaChangeApplicationStatus.APPLIED.value

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        # A load is deleted in the batch that deletes its steps, because no other record of the branch reaches it.
        query = (
            """
        MATCH (:%(schema_change_label)s {branch: $branch_name})-[:%(schema_change_has_step)s]->(:%(step_label)s)
            <-[:%(application_has_step)s]-(load:%(application_label)s {branch: $branch_name})
        WITH DISTINCT load
        MATCH (load)-[:%(application_has_step)s]->(:%(step_label)s)
            -[:%(step_has_migration)s|%(step_has_validation)s]->(load_record)
        CALL (load_record) {
            DETACH DELETE load_record
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_load_records
        MATCH (:%(schema_change_label)s {branch: $branch_name})-[:%(schema_change_has_step)s]->(:%(step_label)s)
            <-[:%(application_has_step)s]-(load:%(application_label)s {branch: $branch_name})
        WITH DISTINCT load
        CALL (load) {
            FOREACH (
                step IN [(load)-[:%(application_has_step)s]->(load_step:%(step_label)s) | load_step] |
                DETACH DELETE step
            )
            DETACH DELETE load
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_loads
        MATCH (merge:%(application_label)s {source_branch: $branch_name})
        WHERE merge.status <> $applied_application_status
        MATCH (merge)-[:%(application_has_step)s]->(:%(step_label)s)
            -[:%(step_has_migration)s|%(step_has_validation)s]->(merge_record)
        CALL (merge_record) {
            DETACH DELETE merge_record
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_merge_records
        MATCH (merge:%(application_label)s {source_branch: $branch_name})
        WHERE merge.status <> $applied_application_status
        MATCH (merge)-[:%(application_has_validation)s]->(merge_validation:%(validation_label)s)
        CALL (merge_validation) {
            DETACH DELETE merge_validation
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_merge_validations
        MATCH (merge:%(application_label)s {source_branch: $branch_name})
        WHERE merge.status <> $applied_application_status
        MATCH (merge)-[:%(application_has_step)s]->(merge_step:%(step_label)s)
        CALL (merge_step) {
            DETACH DELETE merge_step
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_merge_steps
        MATCH (merge:%(application_label)s {source_branch: $branch_name})
        WHERE merge.status <> $applied_application_status
        CALL (merge) {
            DETACH DELETE merge
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_merges
        MATCH (:%(impact_label)s {branch: $branch_name})-[:%(impact_has_step)s]->(:%(step_label)s)
            -[:%(step_has_migration)s|%(step_has_validation)s]->(impact_record)
        CALL (impact_record) {
            DETACH DELETE impact_record
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_impact_records
        MATCH (:%(impact_label)s {branch: $branch_name})-[:%(impact_has_step)s]->(impact_step:%(step_label)s)
        CALL (impact_step) {
            DETACH DELETE impact_step
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_impact_steps
        MATCH (impact:%(impact_label)s {branch: $branch_name})
        CALL (impact) {
            DETACH DELETE impact
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_impacts
        MATCH (:%(schema_change_label)s {branch: $branch_name})-[:%(has_operation)s]->(operation:%(operation_label)s)
        CALL (operation) {
            DETACH DELETE operation
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_operations
        MATCH (schema_change:%(schema_change_label)s {branch: $branch_name})
        CALL (schema_change) {
            DETACH DELETE schema_change
        } IN TRANSACTIONS OF $batch_size ROWS
        RETURN count(*) AS nbr_deleted
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["nbr_deleted"]

    def get_data(self) -> int:
        """Return the number of schema changes deleted."""
        result = self.get_result()
        if result is None:
            return 0
        return result.get_as_type(label="nbr_deleted", return_type=int)


@dataclass(frozen=True)
class StoredSchemaChangeProperties:
    schema_change: Mapping[str, CypherValue]
    operations: tuple[Mapping[str, CypherValue], ...]


@dataclass(frozen=True)
class SchemaChangeAppliedListQueryResult:
    branch: str
    highest_version: int | None
    schema_changes: tuple[StoredSchemaChangeProperties, ...]


def _record_properties(value: CypherValue, label: str) -> Mapping[str, CypherValue]:
    if not isinstance(value, dict):
        raise ValueError(f"The column {label} does not hold the properties of a record")
    return value


def _record_property_list(value: CypherValue, label: str) -> tuple[Mapping[str, CypherValue], ...]:
    if not isinstance(value, list):
        raise ValueError(f"The column {label} does not hold a list of records")
    return tuple(_record_properties(value=item, label=label) for item in value)


class SchemaChangeAppliedListQuery(Query):
    """Return, for each range of a branch and applied times, its applied schema changes with their operations.

    Each row also holds the highest applied version of the branch, which the range does not bound. A range gives one
    row even when the branch has no applied schema change. The schema changes and their operations come in no order.
    """

    name = "schema-change-applied-list"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(self, ranges: Sequence[Mapping[str, str | None]], **kwargs: Any) -> None:
        """Build the query.

        Args:
            ranges: Each range as its `branch`, and `applied_after` and `applied_at_or_before`, each a time or none.

        """
        super().__init__(**kwargs)
        self.params["ranges"] = [dict(applied_range) for applied_range in ranges]
        self.params["applied_status"] = SchemaChangeStatus.APPLIED.value
        query = (
            """
        UNWIND $ranges AS applied_range
        CALL (applied_range) {
            MATCH (schema_change:%(schema_change_label)s {branch: applied_range.branch, status: $applied_status})
            RETURN max(schema_change.version) AS highest_version
        }
        CALL (applied_range) {
            MATCH (schema_change:%(schema_change_label)s {branch: applied_range.branch, status: $applied_status})
            WHERE (applied_range.applied_after IS NULL OR schema_change.applied_at > applied_range.applied_after)
                AND (
                    applied_range.applied_at_or_before IS NULL
                    OR schema_change.applied_at <= applied_range.applied_at_or_before
                )
            CALL (schema_change) {
                MATCH (schema_change)-[:%(has_operation)s]->(operation:%(operation_label)s)
                RETURN collect(operation {.*}) AS operations
            }
            RETURN collect({schema_change: schema_change {.*}, operations: operations}) AS schema_changes
        }
        RETURN applied_range.branch AS branch, highest_version, schema_changes
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["branch", "highest_version", "schema_changes"]

    def get_data(self) -> Generator[SchemaChangeAppliedListQueryResult]:
        for result in self.get_results():
            yield SchemaChangeAppliedListQueryResult(
                branch=result.get_as_type(label="branch", return_type=str),
                highest_version=result.get_as_optional_type(label="highest_version", return_type=int),
                schema_changes=tuple(
                    StoredSchemaChangeProperties(
                        schema_change=_record_properties(value=row.get("schema_change"), label="schema_changes"),
                        operations=_record_property_list(value=row.get("operations"), label="schema_changes"),
                    )
                    for row in _record_property_list(value=result.get(label="schema_changes"), label="schema_changes")
                ),
            )


class SchemaChangeOperationNamesUpdateQuery(Query):
    """Set the summary of applied schema changes of a branch, and the properties given of their operations by position.

    A schema change that is not stored, that belongs to another branch or that is not applied is left as it is.
    """

    name = "schema-change-operation-names-update"
    type = QueryType.WRITE
    insert_return = False

    def __init__(self, branch_name: str, schema_changes: Sequence[Mapping[str, object]], **kwargs: Any) -> None:
        """Build the query.

        Args:
            schema_changes: Each schema change as its `schema_change_id`, its `summary`, and `operations`, a list of
                the `position` of an operation and the `properties` to set on it.

        """
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["schema_changes"] = [dict(schema_change) for schema_change in schema_changes]
        self.params["applied_status"] = SchemaChangeStatus.APPLIED.value
        # No index holds `position`, so each stored operation of a schema change is looked up in the list given.
        query = (
            """
        UNWIND $schema_changes AS moved
        MATCH (schema_change:%(schema_change_label)s {uuid: moved.schema_change_id})
        WHERE schema_change.branch = $branch_name AND schema_change.status = $applied_status
        SET schema_change.summary = moved.summary
        WITH schema_change, moved
        CALL (schema_change, moved) {
            MATCH (schema_change)-[:%(has_operation)s]->(stored_operation:%(operation_label)s)
            UNWIND [item IN moved.operations WHERE item.position = stored_operation.position] AS moved_operation
            SET stored_operation += moved_operation.properties
        }
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)


class SchemaChangeDeleteLoadsOfBranchQuery(Query):
    """Delete the schema changes of a branch that are not staged with their operations, and their loads with the steps and records of each.

    The staged schema change of the branch is kept with its operations and its impact. It runs in one transaction, so
    it is for a branch that holds few schema changes. A step of a merge or of an impact that is linked to one of the
    deleted schema changes is kept and loses that edge.
    """

    name = "schema-change-delete-loads-of-branch"
    type = QueryType.WRITE
    insert_return = False

    def __init__(self, branch_name: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        query = (
            """
        MATCH (schema_change:%(schema_change_label)s {branch: $branch_name})
        WHERE schema_change.status <> $staged_status
        CALL (schema_change) {
            MATCH (schema_change)-[:%(schema_change_has_step)s]->(step:%(step_label)s)
                <-[:%(application_has_step)s]-(load:%(application_label)s {branch: $branch_name})
            CALL (step) {
                MATCH (step)-[:%(step_has_migration)s|%(step_has_validation)s]->(record)
                DETACH DELETE record
            }
            DETACH DELETE step, load
        }
        CALL (schema_change) {
            MATCH (schema_change)-[:%(has_operation)s]->(operation:%(operation_label)s)
            DETACH DELETE operation
        }
        DETACH DELETE schema_change
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)


class SchemaChangeAppliedCreateQuery(Query):
    """Create an applied schema change with its operations and no step, linked to its parent when it has one."""

    name = "schema-change-applied-create"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = True

    def __init__(
        self,
        schema_change_properties: RecordProperties,
        operation_properties: Sequence[RecordProperties],
        parent_id: str | None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params["schema_change"] = schema_change_properties
        self.params["operations"] = list(operation_properties)
        self.params["parent_id"] = parent_id
        if parent_id is not None:
            self.add_to_query("MATCH (parent:%(schema_change_label)s {uuid: $parent_id})" % CYPHER_NAMES)
        self.add_to_query("CREATE (schema_change:%(schema_change_label)s $schema_change)" % CYPHER_NAMES)
        if parent_id is not None:
            self.add_to_query("CREATE (schema_change)-[:%(has_parent)s]->(parent)" % CYPHER_NAMES)
        query = (
            """
        WITH schema_change
        CALL (schema_change) {
            UNWIND $operations AS operation
            CREATE (stored_operation:%(operation_label)s)
            SET stored_operation = operation
            CREATE (schema_change)-[:%(has_operation)s]->(stored_operation)
        }
        RETURN schema_change.uuid AS schema_change_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change_id"]


@dataclass(frozen=True)
class SchemaChangeStageQueryResult:
    schema_change_id: str
    impact_id: str


class SchemaChangeStageQuery(Query):
    """Replace the staged schema change of a branch by a new one, each with its operations and its impact.

    The staged schema change that the branch holds is deleted first, and its impact with its steps and their
    migration and validation records, and each application of an apply that holds a step of it, with the steps of
    that application and their records. A branch without a staged schema change only gets the new records. A staged
    schema change that has a running application of an apply gives no row, and then nothing is deleted or created.
    """

    name = "schema-change-stage"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(
        self,
        branch_name: str,
        schema_change_properties: RecordProperties,
        operation_properties: Sequence[RecordProperties],
        impact_properties: RecordProperties,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        self.params["apply_type"] = SchemaChangeApplicationType.APPLY.value
        self.params["running_application_status"] = SchemaChangeApplicationStatus.RUNNING.value
        self.params["schema_change"] = schema_change_properties
        self.params["operations"] = list(operation_properties)
        self.params["impact"] = impact_properties
        # The schema change is written before its impact, and the impact before its steps are matched, because a
        # completion holds both locks until it commits and only a match after that wait reads the step it created.
        # The schema change is matched again after its lock, because only a new match reads the status then committed.
        query = """
        CALL () {
            OPTIONAL MATCH (candidate:%(schema_change_label)s {branch: $branch_name, status: $staged_status})
            SET candidate._write_lock = true
            REMOVE candidate._write_lock
            WITH collect(candidate.uuid) AS locked_ids
            OPTIONAL MATCH (replaced:%(schema_change_label)s)
            WHERE replaced.uuid IN locked_ids AND replaced.status = $staged_status
            RETURN collect(replaced) AS replaced_changes
        }
        CALL (replaced_changes) {
            UNWIND replaced_changes AS replaced
            MATCH (replaced)-[:%(schema_change_has_step)s]->(:%(step_label)s)
                <-[:%(application_has_step)s]-(running_apply:%(application_label)s)
            WHERE running_apply.application_type = $apply_type
            AND running_apply.status = $running_application_status
            RETURN count(running_apply) AS nbr_running_applies
        }
        WITH replaced_changes, nbr_running_applies
        WHERE nbr_running_applies = 0
        CALL (replaced_changes) {
            UNWIND replaced_changes AS replaced
            %(delete_impact)s
            CALL (replaced) {
                MATCH (replaced)-[:%(schema_change_has_step)s]->(:%(step_label)s)
                    <-[:%(application_has_step)s]-(replaced_apply:%(application_label)s)
                WHERE replaced_apply.application_type = $apply_type
                WITH DISTINCT replaced_apply
                CALL (replaced_apply) {
                    MATCH (replaced_apply)-[:%(application_has_step)s]->(apply_step:%(step_label)s)
                    CALL (apply_step) {
                        MATCH (apply_step)-[:%(step_has_migration)s|%(step_has_validation)s]->(apply_record)
                        DETACH DELETE apply_record
                    }
                    DETACH DELETE apply_step
                }
                DETACH DELETE replaced_apply
            }
            CALL (replaced) {
                MATCH (replaced)-[:%(has_operation)s]->(replaced_operation:%(operation_label)s)
                DETACH DELETE replaced_operation
            }
            DETACH DELETE replaced
        }
        CREATE (schema_change:%(schema_change_label)s $schema_change)
        CREATE (impact:%(impact_label)s $impact)
        CREATE (impact)-[:%(impact_has_schema_change)s]->(schema_change)
        WITH schema_change, impact
        CALL (schema_change) {
            UNWIND $operations AS operation
            CREATE (stored_operation:%(operation_label)s)
            SET stored_operation = operation
            CREATE (schema_change)-[:%(has_operation)s]->(stored_operation)
        }
        RETURN schema_change.uuid AS schema_change_id, impact.uuid AS impact_id
        """ % {**CYPHER_NAMES, "delete_impact": _delete_impact_subquery(schema_change="replaced")}
        self.add_to_query(query)
        self.return_labels = ["schema_change_id", "impact_id"]

    def get_data(self) -> SchemaChangeStageQueryResult | None:
        """Return the IDs of the records created, or none when an apply of the replaced schema change is running."""
        result = self.get_result()
        if result is None:
            return None
        return SchemaChangeStageQueryResult(
            schema_change_id=result.get_as_type(label="schema_change_id", return_type=str),
            impact_id=result.get_as_type(label="impact_id", return_type=str),
        )


@dataclass(frozen=True)
class SchemaChangeStagedQueryResult:
    schema_change: Mapping[str, CypherValue]
    operations: tuple[Mapping[str, CypherValue], ...]
    running_apply_at: str | None


class SchemaChangeStagedQuery(Query):
    """Return the staged schema change of a branch with its operations, and the time of the apply of it that is running.

    The operations come in no order. The time is that of a running application of an apply that holds a step of the
    schema change, or none. A branch that holds more than one staged schema change gives the one created last.
    """

    name = "schema-change-staged"
    type = QueryType.READ
    insert_return = False

    def __init__(self, branch_name: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        self.params["apply_type"] = SchemaChangeApplicationType.APPLY.value
        self.params["running_application_status"] = SchemaChangeApplicationStatus.RUNNING.value
        query = (
            """
        MATCH (schema_change:%(schema_change_label)s {branch: $branch_name, status: $staged_status})
        WITH schema_change
        ORDER BY schema_change.uuid DESC
        LIMIT 1
        CALL (schema_change) {
            MATCH (schema_change)-[:%(has_operation)s]->(operation:%(operation_label)s)
            RETURN collect(operation {.*}) AS operations
        }
        CALL (schema_change) {
            MATCH (schema_change)-[:%(schema_change_has_step)s]->(:%(step_label)s)
                <-[:%(application_has_step)s]-(apply:%(application_label)s)
            WHERE apply.application_type = $apply_type AND apply.status = $running_application_status
            RETURN max(apply.at) AS running_apply_at
        }
        RETURN schema_change {.*} AS schema_change, operations, running_apply_at
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change", "operations", "running_apply_at"]

    def get_data(self) -> SchemaChangeStagedQueryResult | None:
        result = self.get_result()
        if result is None:
            return None
        return SchemaChangeStagedQueryResult(
            schema_change=_record_properties(value=result.get(label="schema_change"), label="schema_change"),
            operations=_record_property_list(value=result.get(label="operations"), label="operations"),
            running_apply_at=result.get_as_optional_type(label="running_apply_at", return_type=str),
        )


@dataclass(frozen=True)
class SchemaChangeStagedVersionQueryResult:
    stored_schema_hash: str
    """The schema hash that the branch stores, as JSON text."""

    default_branch_schema_hash: str | None
    """The schema hash that the default branch stores, as JSON text; none when the database does not hold it."""

    schema_change_id: str | None


class SchemaChangeStagedVersionQuery(Query):
    """Return the schema hashes that a branch and the default branch store, and the ID of the branch's staged schema change.

    A branch that is being deleted gives no row. A branch that holds more than one staged schema change gives the one
    created last.
    """

    name = "schema-change-staged-version"
    type = QueryType.READ
    insert_return = False

    def __init__(self, branch_name: str, default_branch_name: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["default_branch_name"] = default_branch_name
        self.params["deleting_status"] = BranchStatus.DELETING.value
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        query = (
            """
        MATCH (branch:Branch {name: $branch_name})
        WHERE branch.status <> $deleting_status
        OPTIONAL MATCH (default_branch:Branch {name: $default_branch_name})
        RETURN branch.schema_hash AS stored_schema_hash,
            default_branch.schema_hash AS default_branch_schema_hash,
            head(COLLECT {
                MATCH (schema_change:%(schema_change_label)s {branch: $branch_name, status: $staged_status})
                RETURN schema_change.uuid AS schema_change_id
                ORDER BY schema_change_id DESC
                LIMIT 1
            }) AS schema_change_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["stored_schema_hash", "default_branch_schema_hash", "schema_change_id"]

    def get_data(self) -> SchemaChangeStagedVersionQueryResult | None:
        result = self.get_result()
        if result is None:
            return None
        return SchemaChangeStagedVersionQueryResult(
            stored_schema_hash=result.get_as_type(label="stored_schema_hash", return_type=str),
            default_branch_schema_hash=result.get_as_optional_type(label="default_branch_schema_hash", return_type=str),
            schema_change_id=result.get_as_optional_type(label="schema_change_id", return_type=str),
        )


class SchemaChangeStagedDiscardQuery(Query):
    """Delete a schema change staged on a branch with its operations, its impact and the applies of it.

    The impact is deleted with its steps and their migration and validation records, and so is each application of an
    apply that holds a step of the schema change. A schema change that is not the one staged on the branch, or that has
    a running application of an apply, is not matched, and then nothing is deleted.
    """

    name = "schema-change-staged-discard"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(self, branch_name: str, schema_change_id: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["schema_change_id"] = schema_change_id
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        self.params["apply_type"] = SchemaChangeApplicationType.APPLY.value
        self.params["running_application_status"] = SchemaChangeApplicationStatus.RUNNING.value
        # Each lock is taken before the records behind it are matched, and the schema change is matched again after
        # its lock, because a statement that changes either holds that lock until it commits.
        query = """
        MATCH (candidate:%(schema_change_label)s {uuid: $schema_change_id})
        WHERE candidate.branch = $branch_name AND candidate.status = $staged_status
        SET candidate._write_lock = true
        REMOVE candidate._write_lock
        WITH candidate.uuid AS locked_id
        MATCH (schema_change:%(schema_change_label)s {uuid: locked_id})
        WHERE schema_change.status = $staged_status
        AND NOT EXISTS {
            MATCH (schema_change)-[:%(schema_change_has_step)s]->(:%(step_label)s)
                <-[:%(application_has_step)s]-(running_apply:%(application_label)s)
            WHERE running_apply.application_type = $apply_type
            AND running_apply.status = $running_application_status
        }
        %(delete_impact)s
        CALL (schema_change) {
            MATCH (schema_change)-[:%(schema_change_has_step)s]->(:%(step_label)s)
                <-[:%(application_has_step)s]-(apply:%(application_label)s)
            WHERE apply.application_type = $apply_type
            WITH DISTINCT apply
            CALL (apply) {
                MATCH (apply)-[:%(application_has_step)s]->(apply_step:%(step_label)s)
                CALL (apply_step) {
                    MATCH (apply_step)-[:%(step_has_migration)s|%(step_has_validation)s]->(apply_record)
                    DETACH DELETE apply_record
                }
                DETACH DELETE apply_step
            }
            DETACH DELETE apply
        }
        CALL (schema_change) {
            MATCH (schema_change)-[:%(has_operation)s]->(operation:%(operation_label)s)
            DETACH DELETE operation
        }
        DETACH DELETE schema_change
        RETURN locked_id AS discarded_id
        """ % {**CYPHER_NAMES, "delete_impact": _delete_impact_subquery(schema_change="schema_change")}
        self.add_to_query(query)
        self.return_labels = ["discarded_id"]

    def get_data(self) -> bool:
        """Return whether the staged schema change was deleted."""
        return self.get_result() is not None


class SchemaChangeStagedApplyStartQuery(Query):
    """Create the running application of an apply of a staged schema change, with its one running step.

    The step is linked to the schema change and takes its summary. A schema change that is not stored, that is not
    staged on the branch, or that has a running application of an apply gives no row, and then nothing is created.
    """

    name = "schema-change-staged-apply-start"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(
        self,
        schema_change_id: str,
        branch_name: str,
        application_properties: RecordProperties,
        step_properties: RecordProperties,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params["schema_change_id"] = schema_change_id
        self.params["branch_name"] = branch_name
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        self.params["apply_type"] = SchemaChangeApplicationType.APPLY.value
        self.params["running_application_status"] = SchemaChangeApplicationStatus.RUNNING.value
        self.params["application"] = application_properties
        self.params["step"] = step_properties
        # The schema change is matched again after its lock, because only a new match reads the status and the steps
        # that the statement before this one committed.
        query = (
            """
        MATCH (candidate:%(schema_change_label)s {uuid: $schema_change_id})
        SET candidate._write_lock = true
        REMOVE candidate._write_lock
        WITH candidate.uuid AS locked_id
        MATCH (schema_change:%(schema_change_label)s {uuid: locked_id})
        WHERE schema_change.status = $staged_status
        AND schema_change.branch = $branch_name
        AND NOT EXISTS {
            MATCH (schema_change)-[:%(schema_change_has_step)s]->(:%(step_label)s)
                <-[:%(application_has_step)s]-(running_apply:%(application_label)s)
            WHERE running_apply.application_type = $apply_type
            AND running_apply.status = $running_application_status
        }
        CREATE (application:%(application_label)s $application)
        CREATE (step:%(step_label)s $step)
        SET step.summary = schema_change.summary
        CREATE (schema_change)-[:%(schema_change_has_step)s]->(step)
        CREATE (application)-[:%(application_has_step)s]->(step)
        RETURN schema_change.uuid AS schema_change_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change_id"]

    def get_data(self) -> bool:
        """Return whether the application and its step were created."""
        return self.get_result() is not None


_LOCKED_RUNNING_APPLY_MATCH = (
    """
        MATCH (:%(application_label)s {uuid: $application_id})-[:%(application_has_step)s]->(:%(step_label)s)
            <-[:%(schema_change_has_step)s]-(candidate:%(schema_change_label)s)
        SET candidate._write_lock = true
        REMOVE candidate._write_lock
        WITH DISTINCT candidate.uuid AS locked_id
        MATCH (schema_change:%(schema_change_label)s {uuid: locked_id})
            -[:%(schema_change_has_step)s]->(step:%(step_label)s)
            <-[:%(application_has_step)s]-(application:%(application_label)s {uuid: $application_id})
        WHERE schema_change.status = $staged_status
        AND application.application_type = $apply_type
        AND application.status = $running_application_status
        """
    % CYPHER_NAMES
)
"""Matches the running application of an apply by `$application_id`, with its step and its staged schema change.

The schema change is written first and matched again, because a statement that changes it or deletes it holds its lock
until it commits, and only a match after that wait reads the statuses then committed.
"""


def _locked_running_apply_params(application_id: str) -> dict[str, str]:
    return {
        "application_id": application_id,
        "staged_status": SchemaChangeStatus.STAGED.value,
        "apply_type": SchemaChangeApplicationType.APPLY.value,
        "running_application_status": SchemaChangeApplicationStatus.RUNNING.value,
    }


class SchemaChangeStagedApplyUpdateStartQuery(Query):
    """Set the timestamp of the step of the running application of an apply of a staged schema change.

    An application that is not stored, or that is not the running application of an apply of a staged schema change,
    gives no row, and then nothing is written.
    """

    name = "schema-change-staged-apply-update-start"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(self, application_id: str, at: str, updated_at: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params.update(_locked_running_apply_params(application_id=application_id))
        self.params["at"] = at
        self.params["updated_at"] = updated_at
        self.add_to_query(_LOCKED_RUNNING_APPLY_MATCH)
        self.add_to_query(
            """
        SET step.at = $at,
            step.updated_at = $updated_at
        RETURN application.uuid AS application_id
            """
        )
        self.return_labels = ["application_id"]

    def get_data(self) -> bool:
        """Return whether the timestamp of the step was set."""
        return self.get_result() is not None


class SchemaChangeStagedApplyMarkAppliedQuery(Query):
    """Set a staged schema change, the step of its running apply and the application to applied, and delete its impact.

    The schema change gets the version, the time and the parent. The impact is deleted with its steps and their
    migration and validation records. An application that is not stored, that is not the running application of an
    apply of a staged schema change, or a parent that is not stored, gives no row, and then nothing is written.
    """

    name = "schema-change-staged-apply-mark-applied"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(
        self,
        application_id: str,
        version: int,
        parent_id: str | None,
        applied_at: str,
        updated_at: str,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params.update(_locked_running_apply_params(application_id=application_id))
        self.params["parent_id"] = parent_id
        self.params["version"] = version
        self.params["applied_at"] = applied_at
        self.params["updated_at"] = updated_at
        self.params["updated_by"] = self.user_id
        self.params["schema_change_status"] = SchemaChangeStatus.APPLIED.value
        self.params["application_status"] = SchemaChangeApplicationStatus.APPLIED.value
        self.params["step_status"] = SchemaChangeStepStatus.APPLIED.value
        self.add_to_query(_LOCKED_RUNNING_APPLY_MATCH)
        if parent_id is not None:
            self.add_to_query("MATCH (parent:%(schema_change_label)s {uuid: $parent_id})" % CYPHER_NAMES)
        self.add_to_query(_delete_impact_subquery(schema_change="schema_change"))
        self.add_to_query(
            """
        SET schema_change.status = $schema_change_status,
            schema_change.version = $version,
            schema_change.applied_at = $applied_at,
            schema_change.updated_at = $updated_at,
            schema_change.updated_by = $updated_by,
            application.status = $application_status,
            application.updated_at = $updated_at,
            application.updated_by = $updated_by,
            step.status = $step_status,
            step.updated_at = $updated_at
            """
        )
        if parent_id is not None:
            self.add_to_query("CREATE (schema_change)-[:%(has_parent)s]->(parent)" % CYPHER_NAMES)
        self.add_to_query("RETURN application.uuid AS application_id")
        self.return_labels = ["application_id"]

    def get_data(self) -> bool:
        """Return whether the schema change was set to applied."""
        return self.get_result() is not None


class SchemaChangeStagedApplyEndQuery(Query):
    """Set the running application of an apply of a staged schema change to refused or to failed, with the error.

    A refused application has its step set to not reached. A failed one has its step set to failed with the error, and
    the migration records of the step closed: an applied one becomes rolled back, a waiting one cancelled, and a
    running one failed with the error added to its errors. The schema change stays staged. An application that is not
    stored, or that is not the running application of an apply of a staged schema change, gives no row.
    """

    name = "schema-change-staged-apply-end"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(
        self,
        application_id: str,
        status: SchemaChangeApplicationStatus,
        error: str,
        updated_at: str,
        **kwargs: Any,
    ) -> None:
        """Build the query.

        Raises:
            ValueError: When the status is neither refused nor failed.

        """
        super().__init__(**kwargs)
        match status:
            case SchemaChangeApplicationStatus.REFUSED:
                step_status = SchemaChangeStepStatus.NOT_REACHED
            case SchemaChangeApplicationStatus.FAILED:
                step_status = SchemaChangeStepStatus.FAILED
            case _:
                raise ValueError(f"An apply of a staged schema change cannot end with the status {status.value}")
        failed = status == SchemaChangeApplicationStatus.FAILED
        self.params.update(_locked_running_apply_params(application_id=application_id))
        self.params["application_status"] = status.value
        self.params["step_status"] = step_status.value
        self.params["error"] = error
        self.params["updated_at"] = updated_at
        self.params["updated_by"] = self.user_id
        self.add_to_query(_LOCKED_RUNNING_APPLY_MATCH)
        self.add_to_query(
            """
        SET application.status = $application_status,
            application.error = $error,
            application.updated_at = $updated_at,
            application.updated_by = $updated_by,
            step.status = $step_status,
            step.updated_at = $updated_at
            """
        )
        if failed:
            self.params.update(_MIGRATION_CLOSING_PARAMS)
            self.add_to_query("SET step.error = $error")
            self.add_to_query("WITH application, step")
            self.add_to_query(_CLOSE_MIGRATION_RECORDS_SUBQUERY)
        self.add_to_query("RETURN application.uuid AS application_id")
        self.return_labels = ["application_id"]

    def get_data(self) -> bool:
        """Return whether the application was set to the status."""
        return self.get_result() is not None


@dataclass(frozen=True)
class SchemaChangeRunningStagedApplyQueryResult:
    branch: str
    schema_change_id: str
    application_id: str
    step_id: str
    started_at: str
    at: str
    branch_schema_changed_at: str | None
    has_unfinished_migration: bool


class SchemaChangeRunningStagedApplyListQuery(Query):
    """Return the running applications of an apply of a staged schema change, of one branch or of every branch.

    Each row holds the start of the application, its step with its time, the time the schema of the branch last changed
    before the apply, and whether a migration record of the step is waiting or running. The rows are in the order of
    the branch, then of the application.
    """

    name = "schema-change-running-staged-apply-list"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(self, branch_name: str | None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        self.params["apply_type"] = SchemaChangeApplicationType.APPLY.value
        self.params["running_application_status"] = SchemaChangeApplicationStatus.RUNNING.value
        self.params["waiting_migration_status"] = SchemaChangeMigrationStatus.WAITING.value
        self.params["running_migration_status"] = SchemaChangeMigrationStatus.RUNNING.value
        if branch_name is not None:
            self.add_to_query(
                "MATCH (schema_change:%(schema_change_label)s {branch: $branch_name, status: $staged_status})"
                % CYPHER_NAMES
            )
        else:
            # No index holds the status alone, so the read of every branch scans every schema change of the database.
            self.add_to_query("MATCH (schema_change:%(schema_change_label)s {status: $staged_status})" % CYPHER_NAMES)
        query = (
            """
        MATCH (schema_change)-[:%(schema_change_has_step)s]->(step:%(step_label)s)
            <-[:%(application_has_step)s]-(application:%(application_label)s)
        WHERE application.application_type = $apply_type AND application.status = $running_application_status
        RETURN schema_change.branch AS branch,
            schema_change.uuid AS schema_change_id,
            application.uuid AS application_id,
            step.uuid AS step_id,
            application.at AS started_at,
            step.at AS at,
            application.branch_schema_changed_at AS branch_schema_changed_at,
            EXISTS {
                MATCH (step)-[:%(step_has_migration)s]->(record:%(migration_label)s)
                WHERE record.status IN [$waiting_migration_status, $running_migration_status]
            } AS has_unfinished_migration
        ORDER BY branch, application_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = [
            "branch",
            "schema_change_id",
            "application_id",
            "step_id",
            "started_at",
            "at",
            "branch_schema_changed_at",
            "has_unfinished_migration",
        ]

    def get_data(self) -> Generator[SchemaChangeRunningStagedApplyQueryResult]:
        for result in self.get_results():
            yield SchemaChangeRunningStagedApplyQueryResult(
                branch=result.get_as_type(label="branch", return_type=str),
                schema_change_id=result.get_as_type(label="schema_change_id", return_type=str),
                application_id=result.get_as_type(label="application_id", return_type=str),
                step_id=result.get_as_type(label="step_id", return_type=str),
                started_at=result.get_as_type(label="started_at", return_type=str),
                at=result.get_as_type(label="at", return_type=str),
                branch_schema_changed_at=result.get_as_optional_type(label="branch_schema_changed_at", return_type=str),
                has_unfinished_migration=result.get_as_type(label="has_unfinished_migration", return_type=bool),
            )


@dataclass(frozen=True)
class CreatedSchemaChange:
    schema_change_id: str
    application_id: str
    step_id: str


@dataclass(frozen=True)
class StartedApply:
    """The records of an apply of a staged schema change that started."""

    schema_change_id: str
    application_id: str
    step_id: str


@dataclass(frozen=True)
class RunningStagedApply:
    """An apply of a staged schema change whose application is running."""

    branch: str
    schema_change_id: str
    application_id: str
    step_id: str
    started_at: Timestamp
    """The time the apply started, which the grace period of a running apply counts from."""

    at: Timestamp
    """The timestamp of its step: that of the writes of the update once the update started, or else the start of the apply."""

    branch_schema_changed_at: Timestamp | None
    """The time the schema of the branch last changed before the apply; none when the branch had no such time."""

    has_unfinished_migration: bool
    """Whether a migration record of the step is waiting or running."""


@dataclass(frozen=True)
class StagedSchemaChange:
    schema_change_id: str
    impact_id: str
    """The ID of the running impact created with the staged schema change."""


@dataclass(frozen=True)
class StagedSchemaChangeState:
    schema_change: SchemaChange
    operations: tuple[SchemaOperation, ...]
    """The operations of the staged schema change, in their stored order."""

    running_apply_started_at: Timestamp | None
    """The time of the running application of an apply of the staged schema change; none when no apply of it is running."""


@dataclass(frozen=True)
class StagedSchemaVersion:
    """What the staged schema of a branch is built from: the branch's schema and its staged schema change."""

    schema_hash: str | None
    """The hash of the schema that the branch stores; none when the branch stores no hash."""

    default_branch_schema_hash: str | None
    """The hash of the schema that the default branch stores; none when it stores no hash."""

    schema_change_id: str | None
    """The ID of the staged schema change of the branch; none when the branch holds none."""


@dataclass(frozen=True)
class AppliedSchemaChangeVersion:
    schema_change_id: str
    version: int


@dataclass(frozen=True)
class AppliedSchemaChangeRange:
    """The applied schema changes of one branch to read, bounded by the time each one was applied."""

    branch: str
    applied_after: Timestamp | None = None
    applied_at_or_before: Timestamp | None = None


@dataclass(frozen=True)
class AppliedSchemaChanges:
    schema_changes: tuple[StoredSchemaChange, ...]
    """The applied schema changes of a branch inside a range, in version order."""

    highest_version: int | None
    """The highest applied version of the branch, outside the range too; none when the branch has applied none."""


OPERATION_NAME_FIELDS = ("kind", "element_name", "value", "previous_value")
"""The stored fields of an operation that hold the name of a kind, an attribute or a relationship."""


def _read_stored_schema_hash(stored: str | None) -> str | None:
    """Return the main hash of a schema hash that a branch stores as JSON text, or none when it stores none."""
    if stored is None or stored == NULL_VALUE:
        return None
    return SchemaBranchHash.model_validate_json(stored).main


class SchemaChangeRepository:
    """The writes of a load, a rebase, a staging, a discard and an apply, the reads of the applied and staged schema changes, and the branch deletion.

    The ID of each record is its `uuid`, which is time-ordered. Each write is one statement; outside a transaction,
    a write that Neo4j rejects with a transient error runs again.
    """

    def __init__(self, db: InfrahubDatabase, serializer: SchemaChangeRecordSerializer) -> None:
        self.db = db
        self.serializer = serializer

    async def _write(self, query: Query) -> None:
        if self.db.is_transaction:
            # A failed statement aborts the caller's transaction, so only the caller that owns it can run it again.
            await query.execute(db=self.db)
            return
        await self._write_with_retry(query=query)

    @retry_db_transaction(name="schema_change_record_write")
    async def _write_with_retry(self, query: Query) -> None:
        await query.execute(db=self.db)

    async def create_schema_change(
        self,
        *,
        branch: str,
        operations: Sequence[SchemaOperation],
        at: Timestamp,
        user_id: str,
        source: SchemaChangeSource,
    ) -> CreatedSchemaChange:
        """Create a running schema change with its operations, and its running application of a load with one running step, at `at`.

        Every record is created at `at`, so a schema change is never applied before it was created.

        Raises:
            ValueError: When `operations` is empty.

        """
        created_at = at.to_string()
        schema_change = SchemaChange(
            uuid=str(UUIDT()),
            branch=branch,
            status=SchemaChangeStatus.RUNNING,
            source=source,
            summary=build_schema_change_summary(operations=operations),
            format_version=SCHEMA_OPERATION_FORMAT_VERSION,
            created_at=created_at,
            created_by=user_id,
            updated_at=created_at,
            updated_by=user_id,
        )
        stored_operations = [
            self.serializer.operation_to_record(
                uuid=str(UUIDT()), position=position, operation=operation, created_at=created_at, created_by=user_id
            )
            for position, operation in enumerate(operations)
        ]
        application = SchemaChangeApplication(
            uuid=str(UUIDT()),
            branch=branch,
            application_type=SchemaChangeApplicationType.LOAD,
            status=SchemaChangeApplicationStatus.RUNNING,
            at=created_at,
            created_at=created_at,
            created_by=user_id,
            updated_at=created_at,
            updated_by=user_id,
        )
        step = SchemaChangeStep(
            uuid=str(UUIDT()),
            position=0,
            direction=SchemaChangeStepDirection.DIRECT,
            status=SchemaChangeStepStatus.RUNNING,
            at=created_at,
            summary=schema_change.summary,
            source_schema_change_id=schema_change.uuid,
            left_out_operations=(),
            created_at=created_at,
            updated_at=created_at,
        )

        query = await SchemaChangeCreateQuery.init(
            db=self.db,
            schema_change_properties=self.serializer.schema_change_to_properties(record=schema_change),
            operation_properties=[
                self.serializer.operation_to_properties(record=operation) for operation in stored_operations
            ],
            application_properties=self.serializer.application_to_properties(record=application),
            step_properties=self.serializer.step_to_properties(record=step),
        )
        await self._write(query=query)
        return CreatedSchemaChange(
            schema_change_id=schema_change.uuid, application_id=application.uuid, step_id=step.uuid
        )

    async def stage_schema_change(
        self, *, branch: str, operations: Sequence[SchemaOperation], at: Timestamp, user_id: str
    ) -> StagedSchemaChange | None:
        """Store a staged schema change with its operations and a running impact, in place of the one the branch holds.

        The staged schema change that the branch holds is deleted in the same statement, with its operations and its
        impact. The new records are created at `at`; the schema change has no version, no step and no application.

        Returns:
            The IDs of the records; none when the staged schema change that the branch holds has a running application
            of an apply, and then nothing is deleted or created.

        Raises:
            ValueError: When `operations` is empty.

        """
        created_at = at.to_string()
        schema_change = SchemaChange(
            uuid=str(UUIDT()),
            branch=branch,
            status=SchemaChangeStatus.STAGED,
            source=SchemaChangeSource.USER,
            summary=build_schema_change_summary(operations=operations),
            format_version=SCHEMA_OPERATION_FORMAT_VERSION,
            created_at=created_at,
            created_by=user_id,
            updated_at=created_at,
            updated_by=user_id,
        )
        impact = build_running_staged_impact(branch=branch, at=at, user_id=user_id)
        query = SchemaChangeStageQuery(
            branch_name=branch,
            schema_change_properties=self.serializer.schema_change_to_properties(record=schema_change),
            operation_properties=[
                self.serializer.operation_to_properties(
                    record=self.serializer.operation_to_record(
                        uuid=str(UUIDT()),
                        position=position,
                        operation=operation,
                        created_at=created_at,
                        created_by=user_id,
                    )
                )
                for position, operation in enumerate(operations)
            ],
            impact_properties=self.serializer.impact_to_properties(record=impact),
        )
        await self._write(query=query)
        created = query.get_data()
        if created is None:
            return None
        return StagedSchemaChange(schema_change_id=created.schema_change_id, impact_id=created.impact_id)

    async def get_staged_schema_change(self, *, branch: str) -> StagedSchemaChangeState | None:
        """Return the staged schema change of a branch with its operations in their stored order, or none.

        Raises:
            ValueError: When a stored record cannot be read.

        """
        query = SchemaChangeStagedQuery(branch_name=branch)
        await query.execute(db=self.db)
        stored = query.get_data()
        if stored is None:
            return None
        operations = sorted(
            (self.serializer.operation_from_properties(properties=properties) for properties in stored.operations),
            key=lambda operation: operation.position,
        )
        return StagedSchemaChangeState(
            schema_change=self.serializer.schema_change_from_properties(properties=stored.schema_change),
            operations=tuple(self.serializer.record_to_operation(record=operation) for operation in operations),
            running_apply_started_at=Timestamp(stored.running_apply_at)
            if stored.running_apply_at is not None
            else None,
        )

    async def get_staged_schema_version(self, *, branch: str, default_branch: str) -> StagedSchemaVersion:
        """Return the schema hashes that the branch and the default branch store, and the ID of its staged schema change.

        Both are read in one statement.

        Raises:
            BranchNotFoundError: When the database does not hold the branch, or the branch is being deleted.
            ValueError: When a stored schema hash cannot be read.

        """
        query = SchemaChangeStagedVersionQuery(branch_name=branch, default_branch_name=default_branch)
        await query.execute(db=self.db)
        stored = query.get_data()
        if stored is None:
            raise BranchNotFoundError(identifier=branch)
        return StagedSchemaVersion(
            schema_hash=_read_stored_schema_hash(stored.stored_schema_hash),
            default_branch_schema_hash=_read_stored_schema_hash(stored.default_branch_schema_hash),
            schema_change_id=stored.schema_change_id,
        )

    async def discard_staged_schema_change(self, *, branch: str, schema_change_id: str) -> bool:
        """Delete a schema change with its operations and its impact when it is the one staged on a branch, in one statement.

        The applications of an apply of the staged schema change are deleted too, with their steps and records.

        Returns:
            Whether the schema change was deleted. Nothing is deleted when the branch stages another schema change or
            none, or when an apply of it is running.

        """
        query = SchemaChangeStagedDiscardQuery(branch_name=branch, schema_change_id=schema_change_id)
        await self._write(query=query)
        return query.get_data()

    async def start_staged_apply(
        self,
        *,
        schema_change_id: str,
        branch: str,
        at: Timestamp,
        branch_schema_changed_at: Timestamp | None,
        user_id: str,
    ) -> StartedApply | None:
        """Create the running application of an apply of the staged schema change of a branch, with its one running step, at `at`.

        The step is linked to the schema change, which stays staged, and takes its summary.

        Args:
            schema_change_id: The staged schema change to apply.
            branch: The branch that the schema change is staged on.
            at: The time the apply starts, which the step holds until the update of the apply starts.
            branch_schema_changed_at: The time the schema of the branch last changed before the apply.
            user_id: The user who applies the schema change.

        Returns:
            The IDs of the records; None when the schema change is not stored, is not staged on the branch, or has a
            running application of an apply, and then nothing is created.

        """
        created_at = at.to_string()
        application = SchemaChangeApplication(
            uuid=str(UUIDT()),
            branch=branch,
            application_type=SchemaChangeApplicationType.APPLY,
            status=SchemaChangeApplicationStatus.RUNNING,
            at=created_at,
            created_at=created_at,
            created_by=user_id,
            updated_at=created_at,
            updated_by=user_id,
            branch_schema_changed_at=branch_schema_changed_at.to_string()
            if branch_schema_changed_at is not None
            else None,
        )
        step = SchemaChangeStep(
            uuid=str(UUIDT()),
            position=0,
            direction=SchemaChangeStepDirection.DIRECT,
            status=SchemaChangeStepStatus.RUNNING,
            at=created_at,
            summary="",
            source_schema_change_id=schema_change_id,
            left_out_operations=(),
            created_at=created_at,
            updated_at=created_at,
        )
        query = SchemaChangeStagedApplyStartQuery(
            schema_change_id=schema_change_id,
            branch_name=branch,
            application_properties=self.serializer.application_to_properties(record=application),
            step_properties=self.serializer.step_to_properties(record=step),
        )
        await self._write(query=query)
        if not query.get_data():
            return None
        return StartedApply(schema_change_id=schema_change_id, application_id=application.uuid, step_id=step.uuid)

    async def set_staged_apply_update_at(self, *, application_id: str, at: Timestamp) -> bool:
        """Set the timestamp of the step of the running application of an apply to `at`, the timestamp of its update.

        The application keeps the timestamp at which the apply started.

        Returns:
            Whether the timestamp was set; False when the application is not stored, or is not the running application
            of an apply of a staged schema change.

        """
        query = SchemaChangeStagedApplyUpdateStartQuery(
            application_id=application_id, at=at.to_string(), updated_at=Timestamp().to_string()
        )
        await self._write(query=query)
        return query.get_data()

    async def mark_staged_applied(
        self, *, application_id: str, version: int, parent_id: str | None, applied_at: Timestamp, user_id: str
    ) -> bool:
        """Set a staged schema change, the step of its running apply and the application to applied, and delete its impact.

        The schema change gets the version and `applied_at`, and is linked to its parent.

        Returns:
            Whether the schema change was set to applied; False when the application is not stored, is not the running
            application of an apply of a staged schema change, or when the parent is not stored.

        """
        query = SchemaChangeStagedApplyMarkAppliedQuery(
            application_id=application_id,
            version=version,
            parent_id=parent_id,
            applied_at=applied_at.to_string(),
            updated_at=Timestamp().to_string(),
            user_id=user_id,
        )
        await self._write(query=query)
        return query.get_data()

    async def mark_staged_refused(self, *, application_id: str, text: str, user_id: str) -> bool:
        """Set the running application of an apply to refused with the text, and its step to not reached.

        The schema change stays staged.

        Returns:
            Whether the application was set to refused; False when it is not stored, or is not the running
            application of an apply of a staged schema change.

        """
        return await self._end_staged_apply(
            application_id=application_id, status=SchemaChangeApplicationStatus.REFUSED, error=text, user_id=user_id
        )

    async def mark_staged_failed(self, *, application_id: str, error: str, user_id: str) -> bool:
        """Set the running application of an apply and its step to failed with the error, and close the migration records of the step.

        An applied migration record becomes rolled back, a waiting one cancelled, and a running one failed with the
        error added to its errors; a failed one stays failed. The schema change stays staged.

        Returns:
            Whether the application was set to failed; False when it is not stored, or is not the running application
            of an apply of a staged schema change.

        """
        return await self._end_staged_apply(
            application_id=application_id, status=SchemaChangeApplicationStatus.FAILED, error=error, user_id=user_id
        )

    async def mark_stopped_apply_failed(self, *, application_id: str, error: str, user_id: str) -> bool:
        """Set the running application of an apply whose worker stopped, and its step, to failed with the error.

        The migration records of the step are closed as for an apply whose update failed, and the schema change stays
        staged.

        Returns:
            Whether the application was set to failed; False when it is not stored, or is not the running application
            of an apply of a staged schema change.

        """
        return await self._end_staged_apply(
            application_id=application_id, status=SchemaChangeApplicationStatus.FAILED, error=error, user_id=user_id
        )

    async def _end_staged_apply(
        self, *, application_id: str, status: SchemaChangeApplicationStatus, error: str, user_id: str
    ) -> bool:
        query = SchemaChangeStagedApplyEndQuery(
            application_id=application_id,
            status=status,
            error=error,
            updated_at=Timestamp().to_string(),
            user_id=user_id,
        )
        await self._write(query=query)
        return query.get_data()

    async def list_running_staged_applies(self, *, branch: str | None) -> list[RunningStagedApply]:
        """Return the applies of a staged schema change whose application is running, in the order of their branch.

        Args:
            branch: The branch to read; None reads every branch.

        """
        query = SchemaChangeRunningStagedApplyListQuery(branch_name=branch)
        await query.execute(db=self.db)
        return [
            RunningStagedApply(
                branch=row.branch,
                schema_change_id=row.schema_change_id,
                application_id=row.application_id,
                step_id=row.step_id,
                started_at=Timestamp(row.started_at),
                at=Timestamp(row.at),
                branch_schema_changed_at=Timestamp(row.branch_schema_changed_at)
                if row.branch_schema_changed_at is not None
                else None,
                has_unfinished_migration=row.has_unfinished_migration,
            )
            for row in query.get_data()
        ]

    async def mark_applied(
        self,
        *,
        schema_change_id: str,
        step_id: str,
        version: int,
        parent_id: str | None,
        applied_at: Timestamp,
        user_id: str,
    ) -> bool:
        """Set a schema change, the step of its load and its application to applied, and link the schema change to its parent.

        Returns:
            Whether the schema change was set to applied; False when it, the step, its application or the parent is
            not stored, for example because its branch was deleted during the load.

        """
        query = await SchemaChangeMarkAppliedQuery.init(
            db=self.db,
            schema_change_id=schema_change_id,
            step_id=step_id,
            version=version,
            parent_id=parent_id,
            applied_at=applied_at.to_string(),
            updated_at=Timestamp().to_string(),
            user_id=user_id,
        )
        await self._write(query=query)
        return query.get_data()

    async def mark_failed(self, *, schema_change_id: str, step_id: str, error: str, user_id: str) -> bool:
        """Set a schema change, the step of its load and its application to failed, and close the migration records of the step.

        The step and the application both store the error. An applied migration record becomes rolled back, a waiting
        one cancelled, and a running one failed with the error added to its errors; a failed one stays failed.

        Returns:
            Whether the schema change was set to failed; False when it, the step or its application is not stored, for
            example because its branch was deleted during the load.

        """
        query = await SchemaChangeMarkFailedQuery.init(
            db=self.db,
            schema_change_id=schema_change_id,
            step_id=step_id,
            error=error,
            updated_at=Timestamp().to_string(),
            user_id=user_id,
        )
        await self._write(query=query)
        return query.get_data()

    async def create_migration_records(self, *, step_id: str, migrations: Sequence[SchemaUpdateMigrationInfo]) -> None:
        """Create one waiting record under a step for each migration, with the index of the migration as its position.

        The same statement links each record to the stored operation of each of its causes, among the operations of
        the schema change of the step; a cause whose operation position is not stored leaves the record without that
        link.

        Raises:
            QueryError: When the step is not stored.

        """
        if not migrations:
            return

        created_at = Timestamp().to_string()
        records = [
            SchemaChangeMigration(
                uuid=str(UUIDT()),
                position=position,
                migration_name=migration.migration_name,
                path_type=migration.path.path_type,
                schema_kind=migration.path.schema_kind,
                field_name=migration.path.field_name,
                property_name=migration.path.property_name,
                status=SchemaChangeMigrationStatus.WAITING,
                created_at=created_at,
                updated_at=created_at,
            )
            for position, migration in enumerate(migrations)
        ]
        query = await SchemaChangeMigrationCreateQuery.init(
            db=self.db,
            step_id=step_id,
            migrations=[
                self.serializer.migration_to_create_parameter(record=record, causes=migration.causes)
                for record, migration in zip(records, migrations, strict=True)
            ],
        )
        await self._write(query=query)

    async def set_migration_records_status(
        self,
        *,
        step_id: str,
        positions: Sequence[int],
        status: SchemaChangeMigrationStatus,
        nbr_migrations_executed: int | None,
        errors: Sequence[str],
    ) -> None:
        if not positions:
            return

        query = await SchemaChangeMigrationStatusUpdateQuery.init(
            db=self.db,
            step_id=step_id,
            positions=positions,
            status=status,
            nbr_migrations_executed=nbr_migrations_executed,
            errors=errors,
            updated_at=Timestamp().to_string(),
        )
        await self._write(query=query)

    async def get_highest_applied_version(self, *, branch: str) -> AppliedSchemaChangeVersion | None:
        query = await SchemaChangeHighestVersionQuery.init(db=self.db, branch_name=branch)
        await query.execute(db=self.db)
        highest = query.get_data()
        if highest is None:
            return None
        return AppliedSchemaChangeVersion(schema_change_id=highest.schema_change_id, version=highest.version)

    async def get_highest_applied_version_at(self, *, branch: str, at: Timestamp) -> AppliedSchemaChangeVersion | None:
        """Return the applied schema change with the highest version among those whose `applied_at` is at or before `at`."""
        query = await SchemaChangeHighestVersionAtQuery.init(
            db=self.db, branch_name=branch, applied_at_or_before=at.to_string()
        )
        await query.execute(db=self.db)
        highest = query.get_data()
        if highest is None:
            return None
        return AppliedSchemaChangeVersion(schema_change_id=highest.schema_change_id, version=highest.version)

    async def list_applied_schema_changes(
        self, *, ranges: Sequence[AppliedSchemaChangeRange]
    ) -> dict[str, AppliedSchemaChanges]:
        """Return, by branch, the applied schema changes of each range with their operations, and the highest applied version of the branch.

        Every range is read in one query, and each branch of a range has an entry.

        Raises:
            ValueError: When two ranges name the same branch, or when a stored record cannot be read.

        """
        branches = [applied_range.branch for applied_range in ranges]
        for branch in branches:
            if branches.count(branch) > 1:
                raise ValueError(
                    f"The applied schema changes were requested with more than one range for the branch {branch}"
                )
        if not ranges:
            return {}

        query = SchemaChangeAppliedListQuery(
            ranges=[
                {
                    "branch": applied_range.branch,
                    "applied_after": applied_range.applied_after.to_string()
                    if applied_range.applied_after is not None
                    else None,
                    "applied_at_or_before": applied_range.applied_at_or_before.to_string()
                    if applied_range.applied_at_or_before is not None
                    else None,
                }
                for applied_range in ranges
            ]
        )
        await query.execute(db=self.db)
        return {
            row.branch: AppliedSchemaChanges(
                schema_changes=tuple(
                    sorted(
                        (self._stored_schema_change(stored=stored) for stored in row.schema_changes),
                        key=lambda schema_change: schema_change.version,
                    )
                ),
                highest_version=row.highest_version,
            )
            for row in query.get_data()
        }

    def _stored_schema_change(self, stored: StoredSchemaChangeProperties) -> StoredSchemaChange:
        schema_change = self.serializer.schema_change_from_properties(properties=stored.schema_change)
        if schema_change.version is None:
            raise ValueError(f"The applied schema change {schema_change.uuid} has no version")
        operations = sorted(
            (self.serializer.operation_from_properties(properties=properties) for properties in stored.operations),
            key=lambda operation: operation.position,
        )
        return StoredSchemaChange(
            schema_change_id=schema_change.uuid,
            version=schema_change.version,
            summary=schema_change.summary,
            source=schema_change.source,
            operations=tuple(self.serializer.record_to_operation(record=operation) for operation in operations),
        )

    async def move_operation_names(
        self, *, branch: str, operations_by_schema_change: Mapping[str, Sequence[SchemaOperation]]
    ) -> None:
        """Store other names in the operations of applied schema changes of a branch, and the summary that they give.

        Each schema change is given with all its operations in their stored order. Only the kind, the element name,
        the value and the previous value of a stored operation change. A schema change of another branch, or one that
        is not applied, is left as it is.

        Raises:
            ValueError: When a schema change is given with no operation.

        """
        if not operations_by_schema_change:
            return

        query = SchemaChangeOperationNamesUpdateQuery(
            branch_name=branch,
            schema_changes=[
                {
                    "schema_change_id": schema_change_id,
                    "summary": build_schema_change_summary(operations=operations),
                    "operations": [
                        {"position": position, "properties": self._operation_name_properties(operation=operation)}
                        for position, operation in enumerate(operations)
                    ],
                }
                for schema_change_id, operations in operations_by_schema_change.items()
            ],
        )
        await self._write(query=query)

    def _operation_name_properties(self, operation: SchemaOperation) -> RecordProperties:
        properties = self.serializer.operation_to_properties(
            record=self.serializer.operation_to_record(
                uuid="", position=0, operation=operation, created_at="", created_by=""
            )
        )
        return {field: properties[field] for field in OPERATION_NAME_FIELDS if field in properties}

    async def replace_with_upgrade_schema_change(
        self,
        *,
        branch: str,
        operation_groups: Sequence[Sequence[SchemaOperation]],
        version: int,
        parent_id: str | None,
        at: Timestamp,
    ) -> list[str]:
        """Delete the schema changes of a branch and store one applied schema change with the source `upgrade` for each group that holds an operation.

        The first one stored takes `version` and `parent_id`, and each next one the next version and the one before
        it as its parent. They have no step and no application, and are created and applied at `at` by the system
        user. The deleted schema changes go with their operations, and with the steps, the applications and the
        records of their loads, in one statement without batches, so that the caller can run it in its transaction.

        Returns:
            The ID of each schema change stored, in the order of the groups.

        Raises:
            QueryError: When the parent of a schema change is not stored.

        """
        await self._write(query=SchemaChangeDeleteLoadsOfBranchQuery(branch_name=branch))

        created_at = at.to_string()
        created_ids: list[str] = []
        for operations in operation_groups:
            if not operations:
                continue
            schema_change = SchemaChange(
                uuid=str(UUIDT()),
                branch=branch,
                status=SchemaChangeStatus.APPLIED,
                source=SchemaChangeSource.UPGRADE,
                summary=build_schema_change_summary(operations=operations),
                format_version=SCHEMA_OPERATION_FORMAT_VERSION,
                created_at=created_at,
                created_by=SYSTEM_USER_ID,
                updated_at=created_at,
                updated_by=SYSTEM_USER_ID,
                version=version + len(created_ids),
                applied_at=created_at,
            )
            query = SchemaChangeAppliedCreateQuery(
                schema_change_properties=self.serializer.schema_change_to_properties(record=schema_change),
                operation_properties=[
                    self.serializer.operation_to_properties(
                        record=self.serializer.operation_to_record(
                            uuid=str(UUIDT()),
                            position=position,
                            operation=operation,
                            created_at=created_at,
                            created_by=SYSTEM_USER_ID,
                        )
                    )
                    for position, operation in enumerate(operations)
                ],
                parent_id=created_ids[-1] if created_ids else parent_id,
            )
            # The queries run one at a time because they belong to the transaction of the rebase.
            await self._write(query=query)
            created_ids.append(schema_change.uuid)
        return created_ids

    async def delete_branch_schema_changes(self, *, branch: str, batch_size: int) -> int:
        """Delete what a branch loaded, its merges that were not applied and its impacts, and return the number of schema changes deleted.

        An applied merge of the branch is kept with its steps. The deletion must run outside a transaction, because it
        commits each batch of `batch_size` records on its own.
        """
        query = await SchemaChangeDeleteByBranchQuery.init(db=self.db, branch_name=branch, batch_size=batch_size)
        await query.execute(db=self.db)
        return query.get_data()
