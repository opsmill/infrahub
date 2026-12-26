from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_IMPACT_UNFINISHED_STATUSES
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
    from infrahub.core.schema_change.record_serializer import ImpactStepParameter, RecordProperties


class SchemaChangeImpactReplaceQuery(Query):
    """Replace the staged impact of a branch by a waiting one, linked to the staged schema change of the branch.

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


WRITE_STEP_VALIDATIONS_SUBQUERY = (
    """
        CALL (step, planned, operations) {
            UNWIND planned.validations AS validation
            CREATE (record:%(validation_label)s)
            SET record = validation.properties
            CREATE (step)-[:%(step_has_validation)s]->(record)
            WITH operations, record, validation
            UNWIND validation.causes AS cause
            UNWIND [op IN operations WHERE op.position = cause.operation_position] AS source
            CREATE (source)-[:%(caused_validation)s {cause: cause.cause}]->(record)
        }
"""
    % CYPHER_NAMES
)
"""Creates `planned.validations` under the step bound to `step`, with an edge from each operation of `operations` that caused one."""


def write_impact_steps() -> str:
    """Write the matched schema changes and planned steps in `found` under `impact`."""
    return (
        """
    CALL (impact, found) {
        UNWIND found AS item
        WITH item.source AS schema_change, item.planned AS planned
        CALL (schema_change) {
            MATCH (schema_change)-[:%(has_operation)s]->(operation:%(operation_label)s)
            RETURN collect(operation) AS operations
        }
        CREATE (step:%(step_label)s)
        SET step = planned.properties
        CREATE (impact)-[:%(impact_has_step)s]->(step)
        CREATE (schema_change)-[:%(schema_change_has_step)s]->(step)
        WITH step, planned, operations
        CALL (step, planned, operations) {
            UNWIND planned.migrations AS migration
            CREATE (record:%(migration_label)s)
            SET record = migration.properties
            CREATE (step)-[:%(step_has_migration)s]->(record)
            WITH operations, record, migration
            UNWIND migration.causes AS cause
            UNWIND [op IN operations WHERE op.position = cause.operation_position] AS source
            CREATE (source)-[:%(caused_migration)s {cause: cause.cause}]->(record)
        }
"""
        % CYPHER_NAMES
        + WRITE_STEP_VALIDATIONS_SUBQUERY
        + "    }\n"
    )


class SchemaChangeImpactCompleteQuery(Query):
    """Set a running impact to done, and create its steps with their migration and validation records.

    Each step is linked to the impact and to the schema change of the impact. Each record is linked to the stored
    operation of each of its causes, among the operations of that schema change; a cause whose operation position is
    not stored creates no edge. An impact that is not stored, that is neither waiting nor running or that is linked to no schema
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
        steps: Sequence[ImpactStepParameter],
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
        self.params["unfinished_statuses"] = [status.value for status in SCHEMA_CHANGE_IMPACT_UNFINISHED_STATUSES]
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
        WHERE impact.status IN $unfinished_statuses
        SET impact += $impact
        REMOVE impact.stage
        WITH impact, [planned IN $steps | {source: schema_change, planned: planned}] AS found
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.add_to_query(write_impact_steps())
        self.add_to_query("RETURN impact.uuid AS impact_id")
        self.return_labels = ["impact_id"]

    def get_data(self) -> bool:
        """Return whether the impact was set to done."""
        return self.get_result() is not None


@dataclass(frozen=True)
class SchemaChangeImpactUpdateQueryResult:
    written: bool


class _UnfinishedImpactQuery(Query):
    type = QueryType.WRITE
    insert_return = False
    impact_type = SchemaChangeImpactType.STAGED

    def __init__(self, *, impact_id: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["impact_id"] = impact_id
        self.params["unfinished_statuses"] = [status.value for status in SCHEMA_CHANGE_IMPACT_UNFINISHED_STATUSES]
        self.params["impact_type"] = self.impact_type.value
        self.add_to_query(
            "MATCH (impact:%(impact_label)s {uuid: $impact_id, impact_type: $impact_type})" % CYPHER_NAMES
        )
        if self.impact_type is SchemaChangeImpactType.STAGED:
            self.add_to_query("-[:%(impact_has_schema_change)s]->(:%(schema_change_label)s)" % CYPHER_NAMES)
        # A writer ahead of us may have closed the impact while we waited for its lock.
        self.add_to_query(
            """
            SET impact._write_lock = true
            REMOVE impact._write_lock
            WITH impact
            WHERE impact.status IN $unfinished_statuses
            """
        )
        self.return_labels = ["impact_id"]

    def get_data(self) -> SchemaChangeImpactUpdateQueryResult:
        return SchemaChangeImpactUpdateQueryResult(written=self.get_result() is not None)


class SchemaChangeImpactTaskQuery(_UnfinishedImpactQuery):
    name = "schema-change-impact-task"

    def __init__(self, impact_id: str, task_id: str, **kwargs: Any) -> None:
        super().__init__(impact_id=impact_id, **kwargs)
        self.params["task_id"] = task_id
        self.add_to_query("SET impact.task_id = $task_id RETURN impact.uuid AS impact_id")


class SchemaChangeImpactStageQuery(_UnfinishedImpactQuery):
    """Record the stage of a calculation, which also marks a waiting calculation as running."""

    name = "schema-change-impact-stage"

    def __init__(self, *, impact_id: str, stage: str) -> None:
        super().__init__(impact_id=impact_id)
        self.params["stage"] = stage
        self.params["running_status"] = SchemaChangeImpactStatus.RUNNING.value
        self.add_to_query("SET impact.stage = $stage, impact.status = $running_status RETURN impact.uuid AS impact_id")


class SchemaChangeImpactFailQuery(_UnfinishedImpactQuery):
    name = "schema-change-impact-fail"

    def __init__(self, impact_id: str, error: str, **kwargs: Any) -> None:
        super().__init__(impact_id=impact_id, **kwargs)
        self.params["error"] = error
        self.params["failed_status"] = SchemaChangeImpactStatus.FAILED.value
        self.add_to_query(
            """
            SET impact.status = $failed_status, impact.error = $error
            REMOVE impact.stage
            RETURN impact.uuid AS impact_id
            """
        )
