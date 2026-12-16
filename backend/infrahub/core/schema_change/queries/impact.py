from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
    SchemaChangeStatus,
)
from infrahub.core.schema_change.queries.properties import record_properties

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

    from infrahub.core.query import CypherValue
    from infrahub.core.schema_change.record_serializer import RecordProperties


class SchemaChangeImpactReplaceQuery(Query):
    """Replace the staged impact of a branch by a running one, linked to the staged schema change of the branch.

    The staged impact that the branch holds is deleted first, with its steps and their migration and validation
    records. A schema change that is not stored, that belongs to another branch or that is not staged gives no row,
    and then nothing is deleted or created. Unless `allows_running_apply` is set, so does a schema change that has a
    running application of an apply.
    """

    name = "schema-change-impact-replace"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(
        self,
        branch_name: str,
        schema_change_id: str,
        impact_properties: RecordProperties,
        allows_running_apply: bool,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["schema_change_id"] = schema_change_id
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        self.params["staged_impact_type"] = SchemaChangeImpactType.STAGED.value
        self.params["impact"] = impact_properties
        # The schema change is written before its status is read and before the impact, and the impact before its
        # steps are matched, because a completion holds both locks until it commits.
        self.add_to_query(
            """
        MATCH (schema_change:%(schema_change_label)s {uuid: $schema_change_id})
        SET schema_change._write_lock = true
        REMOVE schema_change._write_lock
        WITH schema_change
        WHERE schema_change.branch = $branch_name AND schema_change.status = $staged_status
        """
            % CYPHER_NAMES
        )
        if not allows_running_apply:
            self.params["apply_type"] = SchemaChangeApplicationType.APPLY.value
            self.params["running_application_status"] = SchemaChangeApplicationStatus.RUNNING.value
            # The start of an apply holds the lock of the schema change until it commits, so this match reads it.
            self.add_to_query(
                """
        AND NOT EXISTS {
            MATCH (schema_change)-[:%(schema_change_has_step)s]->(:%(step_label)s)
                <-[:%(application_has_step)s]-(running_apply:%(application_label)s)
            WHERE running_apply.application_type = $apply_type
            AND running_apply.status = $running_application_status
        }
        """
                % CYPHER_NAMES
            )
        query = (
            """
        CALL () {
            MATCH (replaced:%(impact_label)s {branch: $branch_name})
            WHERE replaced.impact_type = $staged_impact_type
            SET replaced._write_lock = true
            REMOVE replaced._write_lock
            WITH replaced
            CALL (replaced) {
                MATCH (replaced)-[:%(impact_has_step)s]->(replaced_step:%(step_label)s)
                CALL (replaced_step) {
                    MATCH (replaced_step)-[:%(step_has_migration)s|%(step_has_validation)s]->(replaced_record)
                    DETACH DELETE replaced_record
                }
                DETACH DELETE replaced_step
            }
            DETACH DELETE replaced
        }
        CREATE (impact:%(impact_label)s $impact)
        CREATE (impact)-[:%(impact_has_schema_change)s]->(schema_change)
        RETURN impact.uuid AS impact_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["impact_id"]

    def get_data(self) -> str | None:
        """Return the ID of the impact created.

        Returns none when the branch does not hold the staged schema change, or when `allows_running_apply` is not set
        and the schema change has a running application of an apply.
        """
        result = self.get_result()
        if result is None:
            return None
        return result.get_as_type(label="impact_id", return_type=str)


class SchemaChangeImpactQuery(Query):
    """Return the properties of an impact, or no row when it is not stored."""

    name = "schema-change-impact"
    type = QueryType.READ
    insert_return = False

    def __init__(self, impact_id: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["impact_id"] = impact_id
        query = (
            """
        MATCH (impact:%(impact_label)s {uuid: $impact_id})
        RETURN impact {.*} AS impact
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["impact"]

    def get_data(self) -> Mapping[str, CypherValue] | None:
        result = self.get_result()
        if result is None:
            return None
        return record_properties(value=result.get(label="impact"), label="impact")


@dataclass(frozen=True)
class SchemaChangeImpactOfSchemaChangeQueryResult:
    schema_change_id: str
    impact: Mapping[str, CypherValue]


class SchemaChangeImpactOfSchemaChangeQuery(Query):
    """Return the impact linked to each of the schema changes given; a schema change without an impact gives no row.

    A schema change has at most one impact: a staging creates its impact on a new schema change, and a replacement
    locks the schema change and deletes every staged impact of the branch before it creates one.
    """

    name = "schema-change-impact-of-schema-change"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(self, schema_change_ids: Sequence[str], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["schema_change_ids"] = list(schema_change_ids)
        query = (
            """
        MATCH (schema_change:%(schema_change_label)s)
        WHERE schema_change.uuid IN $schema_change_ids
        MATCH (schema_change)<-[:%(impact_has_schema_change)s]-(impact:%(impact_label)s)
        RETURN schema_change.uuid AS schema_change_id, impact {.*} AS impact
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change_id", "impact"]

    def get_data(self) -> Generator[SchemaChangeImpactOfSchemaChangeQueryResult]:
        for result in self.get_results():
            yield SchemaChangeImpactOfSchemaChangeQueryResult(
                schema_change_id=result.get_as_type(label="schema_change_id", return_type=str),
                impact=record_properties(value=result.get(label="impact"), label="impact"),
            )


class SchemaChangeImpactCompleteQuery(Query):
    """Set a running impact to done, and create its steps with their migration and validation records.

    Each step is linked to the impact and to the schema change of the impact. Each record is linked to the stored
    operation of each of its causes, among the operations of that schema change; a cause whose operation position is
    not stored creates no edge. An impact that is not stored, that is not running or that is linked to no schema
    change gives no row, and then nothing is written.

    The status is read after a write took the lock of the impact, so the second of two statements on one impact reads
    the status that the first one committed. The operations are collected once because `position` has no index, and a
    subquery that returns nothing keeps the outer row when a cause matches no operation.
    """

    name = "schema-change-impact-complete"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(
        self,
        impact_id: str,
        impact_properties: RecordProperties,
        steps: Sequence[Mapping[str, object]],
        **kwargs: Any,
    ) -> None:
        """Build the query.

        Args:
            impact_properties: The properties to set on the impact; its other properties are kept.
            steps: Each step as its `properties`, and `migrations` and `validations`, each a list of the `properties`
                of a record and its `causes`.

        """
        super().__init__(**kwargs)
        self.params["impact_id"] = impact_id
        self.params["running_status"] = SchemaChangeImpactStatus.RUNNING.value
        self.params["impact"] = impact_properties
        self.params["steps"] = [dict(step) for step in steps]
        # The schema change is locked before its impact, the order of every statement that writes to both.
        query = (
            """
        MATCH (impact:%(impact_label)s {uuid: $impact_id})
            -[:%(impact_has_schema_change)s]->(schema_change:%(schema_change_label)s)
        SET schema_change._write_lock = true
        REMOVE schema_change._write_lock
        WITH impact, schema_change
        SET impact._write_lock = true
        REMOVE impact._write_lock
        WITH impact, schema_change
        WHERE impact.status = $running_status
        SET impact += $impact
        WITH impact, schema_change
        CALL (schema_change) {
            MATCH (schema_change)-[:%(has_operation)s]->(stored_operation:%(operation_label)s)
            RETURN collect(stored_operation) AS operations
        }
        CALL (impact, schema_change, operations) {
            UNWIND $steps AS planned_step
            CREATE (step:%(step_label)s)
            SET step = planned_step.properties
            CREATE (impact)-[:%(impact_has_step)s]->(step)
            CREATE (schema_change)-[:%(schema_change_has_step)s]->(step)
            WITH operations, step, planned_step
            CALL (operations, step, planned_step) {
                UNWIND planned_step.migrations AS migration
                CREATE (migration_record:%(migration_label)s)
                SET migration_record = migration.properties
                CREATE (step)-[:%(step_has_migration)s]->(migration_record)
                WITH operations, migration_record, migration
                UNWIND migration.causes AS migration_cause
                UNWIND [
                    operation IN operations WHERE operation.position = migration_cause.operation_position
                ] AS migration_operation
                CREATE (migration_operation)
                    -[:%(caused_migration)s {cause: migration_cause.cause}]->(migration_record)
            }
            CALL (operations, step, planned_step) {
                UNWIND planned_step.validations AS validation
                CREATE (validation_record:%(validation_label)s)
                SET validation_record = validation.properties
                CREATE (step)-[:%(step_has_validation)s]->(validation_record)
                WITH operations, validation_record, validation
                UNWIND validation.causes AS validation_cause
                UNWIND [
                    operation IN operations WHERE operation.position = validation_cause.operation_position
                ] AS validation_operation
                CREATE (validation_operation)
                    -[:%(caused_validation)s {cause: validation_cause.cause}]->(validation_record)
            }
        }
        RETURN impact.uuid AS impact_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["impact_id"]

    def get_data(self) -> bool:
        """Return whether the impact was set to done."""
        return self.get_result() is not None


class SchemaChangeImpactTaskQuery(Query):
    """Store the ID of the task that calculates a running impact.

    An impact that is not stored, that is not running or that is linked to no schema change gives no row.
    """

    name = "schema-change-impact-task"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(self, impact_id: str, task_id: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["impact_id"] = impact_id
        self.params["task_id"] = task_id
        self.params["running_status"] = SchemaChangeImpactStatus.RUNNING.value
        # The status is read after a write took the lock of the impact, so the second of two statements on one impact
        # reads the status that the first one committed.
        query = (
            """
        MATCH (impact:%(impact_label)s {uuid: $impact_id})
            -[:%(impact_has_schema_change)s]->(:%(schema_change_label)s)
        SET impact._write_lock = true
        REMOVE impact._write_lock
        WITH impact
        WHERE impact.status = $running_status
        SET impact.task_id = $task_id
        RETURN impact.uuid AS impact_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["impact_id"]

    def get_data(self) -> bool:
        """Return whether the task ID was stored."""
        return self.get_result() is not None


class SchemaChangeImpactFailQuery(Query):
    """Set a running impact to failed with an error.

    An impact that is not stored, that is not running or that is linked to no schema change gives no row.
    """

    name = "schema-change-impact-fail"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(self, impact_id: str, error: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["impact_id"] = impact_id
        self.params["error"] = error
        self.params["running_status"] = SchemaChangeImpactStatus.RUNNING.value
        self.params["failed_status"] = SchemaChangeImpactStatus.FAILED.value
        # The status is read after a write took the lock of the impact, so the second of two statements on one impact
        # reads the status that the first one committed.
        query = (
            """
        MATCH (impact:%(impact_label)s {uuid: $impact_id})
            -[:%(impact_has_schema_change)s]->(:%(schema_change_label)s)
        SET impact._write_lock = true
        REMOVE impact._write_lock
        WITH impact
        WHERE impact.status = $running_status
        SET impact.status = $failed_status, impact.error = $error
        RETURN impact.uuid AS impact_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["impact_id"]

    def get_data(self) -> bool:
        """Return whether the impact was set to failed."""
        return self.get_result() is not None
