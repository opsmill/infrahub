from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaChangeStatus, SchemaOperationSection
from infrahub.core.schema_change.models import SchemaChange
from infrahub.core.schema_change.repository import StagedSchemaChangeState
from infrahub.core.schema_change.staging.impact_data_change_reader import (
    ImpactDataChanges,
    KindDataChange,
    StagedImpactDataChangeReader,
)
from infrahub.core.timestamp import Timestamp
from tests.unit.core.schema_change.replay.helpers import rename_kind, set_element_property
from tests.unit.core.schema_change.staging.helpers import (
    DataChangeCountCall,
    FixedImpactRecordKindReader,
    FixedStagedSchemaChangeReader,
    RecordingDataChangeCounter,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.schema_change.operations import SchemaOperation

BRANCH_NAME = "device-serials"
IMPACT_ID = "5c8e1f2d-7a3b-4e96-8d10-b2f4a6c9e357"
STAGED_AT = "2026-03-02T09:00:00.000000Z"
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
CALCULATED_AT = Timestamp("2026-03-02T09:05:00.000000Z")

REQUIRE_SERIAL = set_element_property(
    kind="TestingCard",
    section=SchemaOperationSection.ATTRIBUTES,
    name="serial",
    property_name="optional",
    value=False,
)
RENAME_CARD_TO_BOARD = rename_kind(kind="TestingCard", namespace="Testing", name="Board")


def build_reader(
    *,
    record_kinds: Mapping[str, tuple[str, ...]],
    operations: Sequence[SchemaOperation] | None,
    counter: RecordingDataChangeCounter,
) -> StagedImpactDataChangeReader:
    """Build a reader of a branch that holds a staged schema change of these operations, or none without operations."""
    staged = {}
    if operations is not None:
        staged[BRANCH_NAME] = StagedSchemaChangeState(
            schema_change=SchemaChange(
                uuid="18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d",
                branch=BRANCH_NAME,
                status=SchemaChangeStatus.STAGED,
                source=SchemaChangeSource.USER,
                summary="Require the serial of a card",
                format_version=1,
                created_at=STAGED_AT,
                created_by=USER_ID,
                updated_at=STAGED_AT,
                updated_by=USER_ID,
            ),
            operations=tuple(operations),
            running_apply_started_at=None,
        )
    return StagedImpactDataChangeReader(
        record_kinds=FixedImpactRecordKindReader(kinds=record_kinds),
        staged_schema_changes=FixedStagedSchemaChangeReader(staged=staged),
        counter=counter,
    )


async def test_each_kind_that_a_record_names_has_the_count_of_its_nodes_changed_on_the_branch() -> None:
    counter = RecordingDataChangeCounter(counts={"TestingCard": 4, "TestingRack": 2})
    reader = build_reader(
        record_kinds={IMPACT_ID: ("TestingCard", "TestingRack", "TestingSlot")},
        operations=[REQUIRE_SERIAL],
        counter=counter,
    )

    data_changes = await reader.read(impact_id=IMPACT_ID, branch=BRANCH_NAME, since=CALCULATED_AT)

    assert data_changes == ImpactDataChanges(
        kinds=(
            KindDataChange(kind="TestingCard", count=4),
            KindDataChange(kind="TestingRack", count=2),
            KindDataChange(kind="TestingSlot", count=0),
        ),
        limit_reached=False,
    )
    assert counter.calls == [
        DataChangeCountCall(
            branch=BRANCH_NAME, kinds=("TestingCard", "TestingRack", "TestingSlot"), since=CALCULATED_AT
        )
    ]


async def test_kind_that_the_staged_change_renames_is_counted_under_its_name_on_the_branch_and_keeps_its_new_name() -> (
    None
):
    counter = RecordingDataChangeCounter(counts={"TestingCard": 4, "TestingBoard": 0, "TestingRack": 1})
    reader = build_reader(
        record_kinds={IMPACT_ID: ("TestingBoard", "TestingRack")},
        operations=[RENAME_CARD_TO_BOARD, REQUIRE_SERIAL],
        counter=counter,
    )

    data_changes = await reader.read(impact_id=IMPACT_ID, branch=BRANCH_NAME, since=CALCULATED_AT)

    assert data_changes == ImpactDataChanges(
        kinds=(KindDataChange(kind="TestingBoard", count=4), KindDataChange(kind="TestingRack", count=1)),
        limit_reached=False,
    )
    assert counter.calls == [
        DataChangeCountCall(branch=BRANCH_NAME, kinds=("TestingCard", "TestingRack"), since=CALCULATED_AT)
    ]


async def test_count_that_stopped_at_its_limit_is_reported_with_the_counts() -> None:
    reader = build_reader(
        record_kinds={IMPACT_ID: ("TestingCard",)},
        operations=[REQUIRE_SERIAL],
        counter=RecordingDataChangeCounter(counts={"TestingCard": 4}, limit_reached=True),
    )

    data_changes = await reader.read(impact_id=IMPACT_ID, branch=BRANCH_NAME, since=CALCULATED_AT)

    assert data_changes == ImpactDataChanges(kinds=(KindDataChange(kind="TestingCard", count=4),), limit_reached=True)


async def test_kinds_are_counted_under_the_names_of_the_records_when_the_branch_holds_no_staged_change() -> None:
    reader = build_reader(
        record_kinds={IMPACT_ID: ("TestingBoard",)},
        operations=None,
        counter=RecordingDataChangeCounter(counts={"TestingBoard": 3}),
    )

    data_changes = await reader.read(impact_id=IMPACT_ID, branch=BRANCH_NAME, since=CALCULATED_AT)

    assert data_changes == ImpactDataChanges(kinds=(KindDataChange(kind="TestingBoard", count=3),), limit_reached=False)


async def test_impact_without_a_record_has_no_entry_and_counts_nothing() -> None:
    counter = RecordingDataChangeCounter(counts={})
    reader = build_reader(record_kinds={IMPACT_ID: ()}, operations=[REQUIRE_SERIAL], counter=counter)

    data_changes = await reader.read(impact_id=IMPACT_ID, branch=BRANCH_NAME, since=CALCULATED_AT)

    assert data_changes == ImpactDataChanges(kinds=(), limit_reached=False)
    assert counter.calls == []
