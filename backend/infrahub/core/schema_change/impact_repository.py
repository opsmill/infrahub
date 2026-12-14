from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub_sdk.uuidt import UUIDT

from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
    SchemaChangeMigrationStatus,
    SchemaChangeStatus,
    SchemaChangeStepDirection,
)
from infrahub.core.schema_change.models import (
    SchemaChangeImpact,
    SchemaChangeMigration,
    SchemaChangeStep,
    SchemaChangeValidation,
)
from infrahub.core.schema_change.protocols import StagedImpactStore
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.timestamp import Timestamp
from infrahub.database import retry_db_transaction

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

    from infrahub.core.query import CypherValue
    from infrahub.core.schema_change.models import StagedOperationProblem
    from infrahub.core.schema_change.record_serializer import (
        MigrationCreateParameter,
        RecordProperties,
        SchemaChangeRecordSerializer,
        ValidationCreateParameter,
    )
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.schema_change.staging.impact_builder import (
        BuiltImpact,
        BuiltImpactStep,
        ImpactCalculationFacts,
        PlannedMigration,
    )
    from infrahub.database import InfrahubDatabase


def build_running_staged_impact(*, branch: str, at: Timestamp, user_id: str) -> SchemaChangeImpact:
    """Return a new running impact of the schema change staged on a branch, requested at `at` by `user_id`."""
    return SchemaChangeImpact(
        uuid=str(UUIDT()),
        impact_type=SchemaChangeImpactType.STAGED,
        branch=branch,
        status=SchemaChangeImpactStatus.RUNNING,
        calculated_at=at.to_string(),
        calculated_by=user_id,
        resolutions_hash=SchemaConflictResolutions().hash(),
        refusals=(),
    )


def _record_properties(value: CypherValue, label: str) -> Mapping[str, CypherValue]:
    if not isinstance(value, dict):
        raise ValueError(f"The column {label} does not hold the properties of a record")
    return value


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
        """Return the ID of the impact created, or none when the branch does not hold the staged schema change."""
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
        return _record_properties(value=result.get(label="impact"), label="impact")


@dataclass(frozen=True)
class SchemaChangeImpactOfSchemaChangeQueryResult:
    schema_change_id: str
    impact: Mapping[str, CypherValue]


class SchemaChangeImpactOfSchemaChangeQuery(Query):
    """Return the impact linked to each of the schema changes given; a schema change without an impact gives no row.

    The impacts of one schema change come in the order of their IDs, which is the order of their creation.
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
        ORDER BY schema_change.uuid, impact.uuid
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change_id", "impact"]

    def get_data(self) -> Generator[SchemaChangeImpactOfSchemaChangeQueryResult]:
        for result in self.get_results():
            yield SchemaChangeImpactOfSchemaChangeQueryResult(
                schema_change_id=result.get_as_type(label="schema_change_id", return_type=str),
                impact=_record_properties(value=result.get(label="impact"), label="impact"),
            )


class SchemaChangeImpactCompleteQuery(Query):
    """Set a running impact to done, and create its steps with their migration and validation records.

    Each step is linked to the impact and to the schema change of the impact. Each record is linked to the stored
    operation of each of its causes, among the operations of that schema change; a cause whose operation position is
    not stored creates no edge. An impact that is not stored, that is not running or that is linked to no schema
    change gives no row, and then nothing is written.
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
        # The status is read after a write took the lock of the impact, so the second of two statements on one impact
        # reads the status that the first one committed.
        # The operations are collected once because `position` has no index, and a subquery that returns nothing
        # keeps the outer row when a cause matches no operation.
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


class SchemaChangeImpactRepository(StagedImpactStore):
    """The writes and the reads of the impact of the schema change that is staged on a branch.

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

    @retry_db_transaction(name="schema_change_impact_record_write")
    async def _write_with_retry(self, query: Query) -> None:
        await query.execute(db=self.db)

    async def replace_staged_impact(
        self, *, branch: str, schema_change_id: str, at: Timestamp, user_id: str, allows_running_apply: bool
    ) -> str | None:
        """Delete the staged impact of a branch with its step and records, and create a running one at `at`.

        The new impact is linked to the staged schema change, and is calculated by `user_id`.

        Args:
            branch: The branch that the schema change is staged on.
            schema_change_id: The staged schema change.
            at: The time of the new impact.
            user_id: The user who calculates the impact.
            allows_running_apply: Whether the impact is replaced while an application of an apply of the schema
                change is running, as the apply itself does.

        Returns:
            The ID of the new impact; none when the branch does not hold that staged schema change, or when an apply
            of it is running and `allows_running_apply` is not set, and then nothing is deleted or created.

        """
        impact = build_running_staged_impact(branch=branch, at=at, user_id=user_id)
        query = SchemaChangeImpactReplaceQuery(
            branch_name=branch,
            schema_change_id=schema_change_id,
            impact_properties=self.serializer.impact_to_properties(record=impact),
            allows_running_apply=allows_running_apply,
        )
        await self._write(query=query)
        return query.get_data()

    async def get_impact(self, *, impact_id: str) -> SchemaChangeImpact | None:
        """Return an impact, or none when it is not stored.

        Raises:
            ValueError: When the stored record cannot be read.

        """
        query = SchemaChangeImpactQuery(impact_id=impact_id)
        await query.execute(db=self.db)
        properties = query.get_data()
        if properties is None:
            return None
        return self.serializer.impact_from_properties(properties=properties)

    async def set_impact_task_id(self, *, impact_id: str, task_id: str) -> bool:
        """Store the ID of the task that calculates a running impact.

        Returns:
            Whether the impact was written; False when the impact is not stored, is no longer running, or its staged
            schema change is not stored.

        """
        query = SchemaChangeImpactTaskQuery(impact_id=impact_id, task_id=task_id)
        await self._write(query=query)
        return query.get_data()

    async def get_schema_change_impacts(self, *, schema_change_ids: Sequence[str]) -> dict[str, SchemaChangeImpact]:
        """Return the impact of each schema change that has one, by the ID of the schema change.

        Raises:
            ValueError: When a stored record cannot be read.

        """
        if not schema_change_ids:
            return {}

        query = SchemaChangeImpactOfSchemaChangeQuery(schema_change_ids=schema_change_ids)
        await query.execute(db=self.db)
        return {
            row.schema_change_id: self.serializer.impact_from_properties(properties=row.impact)
            for row in query.get_data()
        }

    async def complete_impact(
        self,
        *,
        impact_id: str,
        built: BuiltImpact | None,
        facts: ImpactCalculationFacts,
        invalid_operations: Sequence[StagedOperationProblem],
        schema_error: str | None,
    ) -> bool:
        """Set a running impact to done with what the calculation read, in one statement.

        With `built`, the statement stores its schema diff, and its one step with the planned migration records and
        the validation records of the step, each linked to the stored operations that caused it. A validation record
        stores at most the first failing nodes up to the limit of a record, and the total of all of them. Without
        `built`, it stores the invalid operations or the schema error, no step and no schema diff.

        Returns:
            Whether the impact was written; False when the impact is not stored, is no longer running, or its staged
            schema change is not stored, and then nothing is written.

        Raises:
            ValueError: When `built` is given together with invalid operations or a schema error, when none of the
                three is given, when a schema error is given together with invalid operations, or when `built` does
                not hold exactly one step.

        """
        is_invalid = bool(invalid_operations) or schema_error is not None
        if (built is None) != is_invalid:
            raise ValueError(
                "The completion of an impact takes either its steps or what makes the staged schema change invalid"
            )
        if schema_error is not None and invalid_operations:
            raise ValueError("The completion of an impact takes a schema error only when no operation is invalid")
        if built is not None and len(built.steps) != 1:
            raise ValueError(f"The impact of a staged schema change holds one step, and {len(built.steps)} were given")

        properties: RecordProperties = {
            "status": SchemaChangeImpactStatus.DONE.value,
            "calculated_at": facts.calculated_at.to_string(),
            "branched_from": facts.branched_from.to_string(),
            "schema_hash": facts.schema_hash,
            "invalid_operations": self.serializer.invalid_operations_to_text(problems=invalid_operations),
        }
        if schema_error is not None:
            properties["schema_error"] = schema_error
        schema_diff = self.serializer.schema_diff_to_text(schema_diff=built.schema_diff if built is not None else None)
        if schema_diff is not None:
            properties["schema_diff"] = schema_diff

        created_at = Timestamp().to_string()
        query = SchemaChangeImpactCompleteQuery(
            impact_id=impact_id,
            impact_properties=properties,
            steps=[self._step_parameter(step=step, created_at=created_at) for step in built.steps]
            if built is not None
            else [],
        )
        await self._write(query=query)
        return query.get_data()

    def _step_parameter(self, step: BuiltImpactStep, created_at: str) -> dict[str, object]:
        record = SchemaChangeStep(
            uuid=str(UUIDT()),
            position=0,
            direction=SchemaChangeStepDirection.DIRECT,
            status=step.status,
            summary=step.step.schema_change.summary,
            source_schema_change_id=step.step.schema_change.schema_change_id,
            left_out_operations=(),
            created_at=created_at,
            updated_at=created_at,
        )
        return {
            "properties": self.serializer.step_to_properties(record=record),
            "migrations": [
                self._migration_parameter(position=position, planned=planned, created_at=created_at)
                for position, planned in enumerate(step.migrations)
            ],
            "validations": [
                self._validation_parameter(position=position, outcome=outcome, created_at=created_at)
                for position, outcome in enumerate(step.validations)
            ],
        }

    def _migration_parameter(
        self, position: int, planned: PlannedMigration, created_at: str
    ) -> MigrationCreateParameter:
        path = planned.migration.path
        record = SchemaChangeMigration(
            uuid=str(UUIDT()),
            position=position,
            migration_name=planned.migration.migration_name,
            path_type=path.path_type,
            schema_kind=path.schema_kind,
            field_name=path.field_name,
            property_name=path.property_name,
            status=SchemaChangeMigrationStatus.PLANNED,
            kind_counts=planned.kind_counts,
            created_at=created_at,
            updated_at=created_at,
        )
        return self.serializer.migration_to_create_parameter(record=record, causes=planned.migration.causes)

    def _validation_parameter(
        self, position: int, outcome: ValidationOutcome, created_at: str
    ) -> ValidationCreateParameter:
        path = outcome.schema_path
        record = SchemaChangeValidation(
            uuid=str(UUIDT()),
            position=position,
            constraint_name=outcome.constraint_name,
            path_type=path.path_type,
            schema_kind=path.schema_kind,
            field_name=path.field_name,
            property_name=path.property_name,
            result=outcome.result,
            error=outcome.error,
            failing_nodes_total=outcome.failing_nodes_total,
            failing_node_ids=outcome.failing_node_ids[:SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES],
            failing_node_details=outcome.failing_node_details[:SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES],
            created_at=created_at,
        )
        return self.serializer.validation_to_create_parameter(record=record, causes=outcome.causes)

    async def fail_impact(self, *, impact_id: str, error: str) -> bool:
        """Set a running impact to failed with the error.

        Returns:
            Whether the impact was written; False when the impact is not stored, is no longer running, or its staged
            schema change is not stored.

        """
        query = SchemaChangeImpactFailQuery(impact_id=impact_id, error=error)
        await self._write(query=query)
        return query.get_data()
