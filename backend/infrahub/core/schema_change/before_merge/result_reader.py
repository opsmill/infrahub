from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from infrahub.core.schema_change.before_merge.state_reader import BeforeMergeCalculationState
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_NOT_STARTED_ERROR,
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_STOPPED_ERROR,
)
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus

if TYPE_CHECKING:
    from infrahub.core.schema_change.before_merge.protocols import (
        BeforeMergeCalculationStateSource,
        BeforeMergeResultSource,
    )
    from infrahub.core.schema_change.models import SchemaChangeImpact


class BeforeMergeResultReader:
    """Read the current result and confirm an apparent interruption before reporting a failure."""

    def __init__(self, *, repository: BeforeMergeResultSource, state_reader: BeforeMergeCalculationStateSource) -> None:
        self.repository = repository
        self.state_reader = state_reader

    async def read(self, *, branch: str) -> SchemaChangeImpact | None:
        """Report an interrupted calculation without changing the stored result."""
        record = await self.repository.get(branch=branch)
        if record is None:
            return None

        state = await self.state_reader.read(record=record)
        if state not in {BeforeMergeCalculationState.NOT_STARTED, BeforeMergeCalculationState.STOPPED}:
            return record

        # A worker can store its result and release its lock between the first read and the lock check.
        current = await self.repository.get(branch=branch)
        if current != record:
            return current
        error = (
            SCHEMA_CHANGE_BEFORE_MERGE_RESULT_NOT_STARTED_ERROR
            if state is BeforeMergeCalculationState.NOT_STARTED
            else SCHEMA_CHANGE_BEFORE_MERGE_RESULT_STOPPED_ERROR
        )
        return replace(record, status=SchemaChangeImpactStatus.FAILED, error=error, stage=None)
