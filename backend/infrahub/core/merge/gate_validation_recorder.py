from __future__ import annotations

from typing import TYPE_CHECKING, override

from infrahub.core.merge.schema_gate import GateValidationRecorder
from infrahub.core.schema_change.before_merge.models import BeforeMergeResult
from infrahub.core.schema_change.record_errors import MERGE_RECORD_ERRORS, BeforeMergeSourceMissingError
from infrahub.log import get_logger

if TYPE_CHECKING:
    from infrahub.core.schema_change.before_merge.models import BeforeMergeReading, BeforeMergeValidation
    from infrahub.core.schema_change.before_merge.protocols import (
        BeforeMergeCounter,
        BeforeMergeNodeIdSource,
        BeforeMergeRecordSource,
        BeforeMergeResultStore,
    )
    from infrahub.core.schema_change.merge_application_repository import CreatedMergeApplication

log = get_logger()


class MergeValidationRecorder(GateValidationRecorder):
    """Replaces the pre-merge result of the branch when the validation refuses the merge, and stores nothing otherwise."""

    def __init__(
        self,
        node_id_reader: BeforeMergeNodeIdSource,
        migration_counter: BeforeMergeCounter,
        record_builder: BeforeMergeRecordSource,
        result_store: BeforeMergeResultStore,
    ) -> None:
        self.node_id_reader = node_id_reader
        self.migration_counter = migration_counter
        self.record_builder = record_builder
        self.result_store = result_store

    @override
    async def record(
        self,
        *,
        reading: BeforeMergeReading,
        validation: BeforeMergeValidation,
        application: CreatedMergeApplication | None,
        user_id: str,
    ) -> bool:
        if not validation.refuses_merge:
            return True
        try:
            node_ids = await self.node_id_reader.read(reading=reading)
            counts = await self.migration_counter.count(reading=reading, validation=validation, node_ids=node_ids)
            result = BeforeMergeResult(reading=reading, validation=validation, counts=counts)
            records = self.record_builder.build(result=result, user_id=user_id)
            await self.result_store.store_done(branch=reading.source_branch.name, records=records)
        except* (*MERGE_RECORD_ERRORS, BeforeMergeSourceMissingError):
            log.exception(
                "merge.schema_gate.result_not_stored",
                source_branch=reading.source_branch.name,
                destination_branch=reading.destination_branch.name,
            )
        else:
            return True
        return False
