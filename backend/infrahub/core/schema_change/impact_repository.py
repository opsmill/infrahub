from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub_sdk.uuidt import UUIDT

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES
from infrahub.core.schema_change.enums import (
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
    SchemaChangeMigrationStatus,
    SchemaChangeStepDirection,
)
from infrahub.core.schema_change.models import (
    SchemaChangeImpact,
    SchemaChangeMigration,
    SchemaChangeStep,
    SchemaChangeValidation,
)
from infrahub.core.schema_change.protocols import StagedImpactStore
from infrahub.core.schema_change.queries.impact import (
    SchemaChangeImpactCompleteQuery,
    SchemaChangeImpactFailQuery,
    SchemaChangeImpactOfSchemaChangeQuery,
    SchemaChangeImpactQuery,
    SchemaChangeImpactReplaceQuery,
    SchemaChangeImpactTaskQuery,
)
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.timestamp import Timestamp
from infrahub.database import retry_db_transaction

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.query import Query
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


class SchemaChangeImpactRepository(StagedImpactStore):
    """The writes and the reads of the impact of the schema change that is staged on a branch.

    The ID of each record is its `uuid`, which is time-ordered. Each read and each write is one statement; outside a
    transaction, a statement that Neo4j rejects with a transient error runs again.
    """

    def __init__(self, db: InfrahubDatabase, serializer: SchemaChangeRecordSerializer) -> None:
        self.db = db
        self.serializer = serializer

    async def _execute(self, query: Query) -> None:
        if self.db.is_transaction:
            # A failed statement aborts the caller's transaction, so only the caller that owns it can run it again.
            await query.execute(db=self.db)
            return
        await self._execute_with_retry(query=query)

    @retry_db_transaction(name="schema_change_impact_record_query")
    async def _execute_with_retry(self, query: Query) -> None:
        await query.execute(db=self.db)

    async def replace_staged_impact_for_recalculation(
        self, *, branch: str, schema_change_id: str, at: Timestamp, user_id: str
    ) -> str | None:
        """Delete the staged impact of a branch with its step and records, and create a running one at `at`.

        The new impact is linked to the staged schema change, and is calculated by `user_id`.

        Returns:
            The ID of the new impact; none when the branch does not hold that staged schema change, or when an apply
            of it is running, and then nothing is deleted or created.

        """
        return await self._replace_staged_impact(
            branch=branch, schema_change_id=schema_change_id, at=at, user_id=user_id, allows_running_apply=False
        )

    async def replace_staged_impact_for_apply(
        self, *, branch: str, schema_change_id: str, at: Timestamp, user_id: str
    ) -> str | None:
        """Delete the staged impact of a branch with its step and records, and create a running one at `at`.

        The new impact is linked to the staged schema change, and is calculated by `user_id`. The impact is also
        replaced while an apply of the schema change is running, because an apply replaces the impact of the schema
        change it applies.

        Returns:
            The ID of the new impact; none when the branch does not hold that staged schema change, and then nothing
            is deleted or created.

        """
        return await self._replace_staged_impact(
            branch=branch, schema_change_id=schema_change_id, at=at, user_id=user_id, allows_running_apply=True
        )

    async def _replace_staged_impact(
        self, *, branch: str, schema_change_id: str, at: Timestamp, user_id: str, allows_running_apply: bool
    ) -> str | None:
        impact = build_running_staged_impact(branch=branch, at=at, user_id=user_id)
        query = SchemaChangeImpactReplaceQuery(
            branch_name=branch,
            schema_change_id=schema_change_id,
            impact_properties=self.serializer.impact_to_properties(record=impact),
            allows_running_apply=allows_running_apply,
        )
        await self._execute(query=query)
        return query.get_data()

    async def get_impact(self, *, impact_id: str) -> SchemaChangeImpact | None:
        """Return an impact, or none when it is not stored.

        Raises:
            ValueError: When the stored record cannot be read.

        """
        query = SchemaChangeImpactQuery(impact_id=impact_id)
        await self._execute(query=query)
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
        await self._execute(query=query)
        return query.get_data()

    async def get_schema_change_impacts(self, *, schema_change_ids: Sequence[str]) -> dict[str, SchemaChangeImpact]:
        """Return the impact of each schema change that has one, by the ID of the schema change.

        Raises:
            ValueError: When a stored record cannot be read, or when a schema change is linked to more than one impact.

        """
        if not schema_change_ids:
            return {}

        query = SchemaChangeImpactOfSchemaChangeQuery(schema_change_ids=schema_change_ids)
        await self._execute(query=query)
        impacts: dict[str, SchemaChangeImpact] = {}
        for row in query.get_data():
            if row.schema_change_id in impacts:
                raise ValueError(f"The schema change {row.schema_change_id} is linked to more than one impact")
            impacts[row.schema_change_id] = self.serializer.impact_from_properties(properties=row.impact)
        return impacts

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

        With `built`, the statement stores its one step with the planned migration records and the validation records
        of the step, each linked to the stored operations that caused it. A validation record stores at most the first
        failing nodes up to the limit of a record, and the total of all of them. Without `built`, it stores the invalid
        operations or the schema error and no step.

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

        created_at = Timestamp().to_string()
        query = SchemaChangeImpactCompleteQuery(
            impact_id=impact_id,
            impact_properties=properties,
            steps=[self._step_parameter(step=step, created_at=created_at) for step in built.steps]
            if built is not None
            else [],
        )
        await self._execute(query=query)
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
            kind_counts=() if planned.kind_counts is None else planned.kind_counts,
            kind_counts_unknown_reason=planned.kind_counts_unknown_reason,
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
        await self._execute(query=query)
        return query.get_data()
