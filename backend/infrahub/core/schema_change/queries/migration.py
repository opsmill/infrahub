from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import SchemaChangeMigrationStatus

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.schema_change.record_serializer import MigrationCreateParameter
    from infrahub.database import InfrahubDatabase


MIGRATION_CLOSING_PARAMS: Mapping[str, str] = MappingProxyType(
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


CLOSE_MIGRATION_RECORDS_SUBQUERY = (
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
