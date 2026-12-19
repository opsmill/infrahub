from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub_sdk.uuidt import UUIDT

from infrahub.core.schema_change.before_merge.protocols import (
    BeforeMergeCalculationStore,
    BeforeMergeRequestStore,
    BeforeMergeResultStore,
)
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_IMPACT_STAGE_WAITING
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus, SchemaChangeImpactType
from infrahub.core.schema_change.models import SchemaChangeImpact
from infrahub.core.schema_change.queries.before_merge import (
    BeforeMergeCompleteQuery,
    BeforeMergeFailQuery,
    BeforeMergeGetQuery,
    BeforeMergeSetStageQuery,
    BeforeMergeSetTaskQuery,
    BeforeMergeStartQuery,
    BeforeMergeStoreDoneQuery,
)
from infrahub.core.schema_change.record_errors import BeforeMergeSourceMissingError
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.database import retry_db_transaction

if TYPE_CHECKING:
    from infrahub.core.query import Query
    from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecords
    from infrahub.core.schema_change.record_serializer import (
        ImpactStepParameter,
        RecordProperties,
        SchemaChangeRecordSerializer,
    )
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase


class BeforeMergeResultRepository(BeforeMergeResultStore, BeforeMergeCalculationStore, BeforeMergeRequestStore):
    """Keep the most recent pre-merge calculation of each branch."""

    def __init__(self, *, db: InfrahubDatabase, serializer: SchemaChangeRecordSerializer) -> None:
        self.db = db
        self.serializer = serializer

    async def _write(self, *, query: Query) -> None:
        if self.db.is_transaction:
            await query.execute(db=self.db)
            return
        await self._write_with_retry(query=query)

    @retry_db_transaction(name="schema_change_before_merge_write")
    async def _write_with_retry(self, *, query: Query) -> None:
        await query.execute(db=self.db)

    async def get(self, *, branch: str) -> SchemaChangeImpact | None:
        query = BeforeMergeGetQuery(branch_name=branch)
        await query.execute(db=self.db)
        result = query.get_data()
        if result is None:
            return None
        return self.serializer.impact_from_properties(properties=result.impact)

    async def start(self, *, branch: str, at: Timestamp, user_id: str, expected_impact_id: str | None) -> str | None:
        """Reserve the calculation if the branch is available and the observed result is still current."""
        impact = SchemaChangeImpact(
            uuid=str(UUIDT()),
            impact_type=SchemaChangeImpactType.BEFORE_MERGE,
            branch=branch,
            status=SchemaChangeImpactStatus.RUNNING,
            stage=SCHEMA_CHANGE_IMPACT_STAGE_WAITING,
            calculated_at=at.to_string(),
            calculated_by=user_id,
            resolutions_hash=SchemaConflictResolutions().hash(),
            refusals=(),
        )
        query = BeforeMergeStartQuery(
            branch_name=branch,
            impact=self.serializer.impact_to_properties(record=impact),
            expected_impact_id=expected_impact_id,
        )
        await self._write(query=query)
        result = query.get_data()
        return result.impact_id if result is not None else None

    async def set_task(self, *, impact_id: str, task_id: str) -> bool:
        query = BeforeMergeSetTaskQuery(impact_id=impact_id, task_id=task_id)
        await self._write(query=query)
        return query.get_data().written

    async def set_stage(self, *, impact_id: str, stage: str) -> bool:
        query = BeforeMergeSetStageQuery(impact_id=impact_id, stage=stage)
        await self._write(query=query)
        return query.get_data().written

    async def fail(self, *, impact_id: str, error: str) -> bool:
        query = BeforeMergeFailQuery(impact_id=impact_id, error=error)
        await self._write(query=query)
        return query.get_data().written

    async def complete(self, *, impact_id: str, records: BeforeMergeRecords) -> bool:
        """Complete a running calculation under the ID and task of the original request."""
        properties = self.serializer.impact_to_properties(record=records.impact)
        del properties["uuid"]
        properties.pop("task_id", None)
        query = BeforeMergeCompleteQuery(
            branch_name=records.impact.branch,
            impact_id=impact_id,
            impact=properties,
            steps=self._steps(records=records),
            data_validations=self._data_validations(records=records),
        )
        await self._write(query=query)
        return query.get_data().written

    async def store_done(self, *, branch: str, records: BeforeMergeRecords) -> None:
        """Replace the branch's result with the merge's calculation, including its new ID.

        Raises:
            BeforeMergeSourceMissingError: If the branch or a source schema change is unavailable.
            ValueError: If the result belongs to another branch.

        """
        if branch != records.impact.branch:
            raise ValueError("The pre-merge result belongs to a different branch")
        query = BeforeMergeStoreDoneQuery(
            branch_name=branch,
            impact=self.serializer.impact_to_properties(record=records.impact),
            steps=self._steps(records=records),
            data_validations=self._data_validations(records=records),
        )
        await self._write(query=query)
        if query.get_data() is None:
            raise BeforeMergeSourceMissingError("The branch or a schema change of the pre-merge result is missing")

    def _steps(self, *, records: BeforeMergeRecords) -> list[ImpactStepParameter]:
        return [self.serializer.impact_step_to_create_parameter(records=step) for step in records.steps]

    def _data_validations(self, *, records: BeforeMergeRecords) -> list[RecordProperties]:
        return [self.serializer.validation_to_properties(record=record) for record in records.data_validations]
