from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeMigrationStatus,
    SchemaChangeStatus,
    SchemaChangeStepStatus,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema_change.record_serializer import RecordProperties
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
