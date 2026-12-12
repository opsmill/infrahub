from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub_sdk.uuidt import UUIDT

from infrahub.core.constants import SYSTEM_USER_ID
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
from infrahub.exceptions import QueryError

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
        self.params["applied_migration_status"] = SchemaChangeMigrationStatus.APPLIED.value
        self.params["rolled_back_migration_status"] = SchemaChangeMigrationStatus.ROLLED_BACK.value
        self.params["waiting_migration_status"] = SchemaChangeMigrationStatus.WAITING.value
        self.params["cancelled_migration_status"] = SchemaChangeMigrationStatus.CANCELLED.value
        self.params["running_migration_status"] = SchemaChangeMigrationStatus.RUNNING.value
        self.params["failed_migration_status"] = SchemaChangeMigrationStatus.FAILED.value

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
        self.add_to_query(self._close_migration_records_query())
        self.add_to_query("RETURN schema_change.uuid AS schema_change_id")
        self.return_labels = ["schema_change_id"]

    def _close_migration_records_query(self) -> str:
        return (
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
        WITH schema_change
        """
            % CYPHER_NAMES
        )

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
    that application and their records. A branch without a staged schema change only gets the new records.
    """

    name = "schema-change-stage"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = True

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
        self.params["schema_change"] = schema_change_properties
        self.params["operations"] = list(operation_properties)
        self.params["impact"] = impact_properties
        # The schema change is written before its impact, and the impact before its steps are matched, because a
        # completion holds both locks until it commits and only a match after that wait reads the step it created.
        # The schema change is matched again after its lock, because only a new match reads the status then committed.
        query = (
            """
        CALL () {
            MATCH (candidate:%(schema_change_label)s {branch: $branch_name, status: $staged_status})
            SET candidate._write_lock = true
            REMOVE candidate._write_lock
            WITH candidate.uuid AS locked_id
            MATCH (replaced:%(schema_change_label)s {uuid: locked_id})
            WHERE replaced.status = $staged_status
            CALL (replaced) {
                MATCH (replaced)<-[:%(impact_has_schema_change)s]-(replaced_impact:%(impact_label)s)
                SET replaced_impact._write_lock = true
                REMOVE replaced_impact._write_lock
                WITH replaced_impact
                CALL (replaced_impact) {
                    MATCH (replaced_impact)-[:%(impact_has_step)s]->(replaced_step:%(step_label)s)
                    CALL (replaced_step) {
                        MATCH (replaced_step)-[:%(step_has_migration)s|%(step_has_validation)s]->(replaced_record)
                        DETACH DELETE replaced_record
                    }
                    DETACH DELETE replaced_step
                }
                DETACH DELETE replaced_impact
            }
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
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change_id", "impact_id"]

    def get_data(self) -> SchemaChangeStageQueryResult:
        """Return the IDs of the records created.

        Raises:
            QueryError: When the query returned no row.

        """
        result = self.get_result()
        if result is None:
            raise QueryError(query=self.get_query(), params=self.params)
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


class SchemaChangeStagedDiscardQuery(Query):
    """Delete the staged schema change of a branch with its operations, its impact and the applies of it.

    The impact is deleted with its steps and their migration and validation records, and so is each application of an
    apply that holds a step of the schema change. A staged schema change that has a running application of an apply
    is not matched, and then nothing is deleted.
    """

    name = "schema-change-staged-discard"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(self, branch_name: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        self.params["apply_type"] = SchemaChangeApplicationType.APPLY.value
        self.params["running_application_status"] = SchemaChangeApplicationStatus.RUNNING.value
        # Each lock is taken before the records behind it are matched, and the schema change is matched again after
        # its lock, because a statement that changes either holds that lock until it commits.
        query = (
            """
        MATCH (candidate:%(schema_change_label)s {branch: $branch_name, status: $staged_status})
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
        CALL (schema_change) {
            MATCH (schema_change)<-[:%(impact_has_schema_change)s]-(impact:%(impact_label)s)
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
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["discarded_id"]

    def get_data(self) -> str | None:
        """Return the ID of the staged schema change that was deleted, or None when none was."""
        result = self.get_result()
        if result is None:
            return None
        return result.get_as_type(label="discarded_id", return_type=str)


@dataclass(frozen=True)
class CreatedSchemaChange:
    schema_change_id: str
    application_id: str
    step_id: str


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


class SchemaChangeRepository:
    """The writes of a load, a rebase, a staging and a discard, the reads of the applied and staged schema changes, and the deletion by branch.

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
    ) -> StagedSchemaChange:
        """Store a staged schema change with its operations and a running impact, in place of the one the branch holds.

        The staged schema change that the branch holds is deleted in the same statement, with its operations and its
        impact. The new records are created at `at`; the schema change has no version, no step and no application.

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

    async def discard_staged_schema_change(self, *, branch: str) -> str | None:
        """Delete the staged schema change of a branch with its operations and its impact, in one statement.

        The applications of an apply of the staged schema change are deleted too, with their steps and records.

        Returns:
            The ID of the staged schema change that was deleted; None when the branch holds none, or when an apply of
            it is running, and then nothing is deleted.

        """
        query = SchemaChangeStagedDiscardQuery(branch_name=branch)
        await self._write(query=query)
        return query.get_data()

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
