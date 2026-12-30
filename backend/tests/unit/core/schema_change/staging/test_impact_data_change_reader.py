from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaChangeStatus, SchemaOperationSection
from infrahub.core.schema_change.models import SchemaChange
from infrahub.core.schema_change.repository import StagedSchemaChangeState
from infrahub.core.schema_change.staging.impact_data_change_reader import StagedImpactDataChangeReader
from infrahub.core.timestamp import Timestamp
from tests.unit.core.schema_change.replay.helpers import rename_kind, set_element_property
from tests.unit.core.schema_change.staging.helpers import (
    DataChangeCheckCall,
    FixedImpactRecordKindReader,
    FixedStagedSchemaChangeReader,
    RecordingDataChangeChecker,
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
    checker: RecordingDataChangeChecker,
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
        checker=checker,
    )


@dataclass(frozen=True)
class ReadCase:
    name: str
    record_kinds: tuple[str, ...]
    operations: list[SchemaOperation] | None
    changed_kinds: list[str]
    expected: bool | None
    expected_calls: list[tuple[str, ...]]
    """The kinds of each check, in the order of the checks."""

    answer_without_change: bool | None = False


READ_CASES: list[ReadCase] = [
    ReadCase(
        name="a_kind_that_a_record_names_changed",
        record_kinds=("TestingCard", "TestingRack", "TestingSlot"),
        operations=[REQUIRE_SERIAL],
        changed_kinds=["TestingRack"],
        expected=True,
        expected_calls=[("TestingCard", "TestingRack", "TestingSlot")],
    ),
    ReadCase(
        name="no_kind_that_a_record_names_changed",
        record_kinds=("TestingCard", "TestingRack"),
        operations=[REQUIRE_SERIAL],
        changed_kinds=["TestingSlot"],
        expected=False,
        expected_calls=[("TestingCard", "TestingRack")],
    ),
    ReadCase(
        name="a_kind_that_the_staged_change_renames_is_read_under_its_name_on_the_branch",
        record_kinds=("TestingBoard", "TestingRack"),
        operations=[RENAME_CARD_TO_BOARD, REQUIRE_SERIAL],
        changed_kinds=["TestingCard"],
        expected=True,
        expected_calls=[("TestingCard", "TestingRack")],
    ),
    ReadCase(
        name="kinds_are_read_under_the_names_of_the_records_when_the_branch_holds_no_staged_change",
        record_kinds=("TestingBoard",),
        operations=None,
        changed_kinds=["TestingBoard"],
        expected=True,
        expected_calls=[("TestingBoard",)],
    ),
    ReadCase(
        name="the_answer_is_not_known_when_the_checker_cannot_tell",
        record_kinds=("TestingCard",),
        operations=[REQUIRE_SERIAL],
        changed_kinds=[],
        expected=None,
        expected_calls=[("TestingCard",)],
        answer_without_change=None,
    ),
    ReadCase(
        name="an_impact_without_a_record_reads_nothing",
        record_kinds=(),
        operations=[REQUIRE_SERIAL],
        changed_kinds=["TestingCard"],
        expected=False,
        expected_calls=[],
    ),
]


@pytest.mark.parametrize("case", READ_CASES, ids=lambda case: case.name)
async def test_read_tells_whether_the_branch_changed_a_node_of_a_kind_that_a_record_names(case: ReadCase) -> None:
    checker = RecordingDataChangeChecker(
        changed_kinds=case.changed_kinds, answer_without_change=case.answer_without_change
    )
    reader = build_reader(record_kinds={IMPACT_ID: case.record_kinds}, operations=case.operations, checker=checker)

    data_changed = await reader.read(impact_id=IMPACT_ID, branch=BRANCH_NAME, since=CALCULATED_AT)

    assert data_changed is case.expected
    assert checker.calls == [
        DataChangeCheckCall(branch=BRANCH_NAME, kinds=kinds, since=CALCULATED_AT) for kinds in case.expected_calls
    ]
