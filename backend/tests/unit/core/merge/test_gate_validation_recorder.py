from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.merge.gate_validation_recorder import MergeValidationRecorder
from infrahub.core.schema_change.before_merge.models import BeforeMergeValidation
from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecordBuilder
from tests.unit.core.schema_change.before_merge.helpers import build_reading

from .helpers import (
    RecordingBeforeMergeMigrationCounter,
    RecordingBeforeMergeNodeIdReader,
    RecordingBeforeMergeResultStore,
    build_merge_plan,
)

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch


async def test_validation_that_accepts_the_merge_misses_no_detail_and_stores_nothing(
    equivalence_base_schema: SchemaBranch,
) -> None:
    order: list[str] = []
    recorder = MergeValidationRecorder(
        node_id_reader=RecordingBeforeMergeNodeIdReader(order=order),
        migration_counter=RecordingBeforeMergeMigrationCounter(order=order),
        record_builder=BeforeMergeRecordBuilder(),
        result_store=RecordingBeforeMergeResultStore(order=order),
    )

    has_stored_details = await recorder.record(
        reading=build_reading(plan=build_merge_plan(base_schema=equivalence_base_schema)),
        validation=BeforeMergeValidation(steps=(), constraint_result=None),
        application=None,
        user_id="4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64",
    )

    assert has_stored_details
    assert order == []
