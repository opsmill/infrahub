from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import DiffAction
from infrahub.core.diff.model.path import BranchTrackingId, ConflictSelection, EnrichedDiffConflict
from infrahub.core.schema_change.replay.conflict_resolutions import (
    ConflictSide,
    SchemaConflictResolutionReader,
    SchemaConflictResolutions,
    SchemaPropertyResolution,
)
from tests.unit.core.schema_change.helpers import schema_element_id
from tests.unit.core.schema_change.replay.helpers import (
    DiffRequest,
    FakeBranchDiffReader,
    attribute_key,
    kind_key,
    relationship_key,
)

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey

BRANCH_NAME = "add-rack-units"
DEVICE = "TestingDevice"
INTERFACE = "TestingInterface"
DATA_NODE_ID = "8a1f5c0e-3b7d-4e2a-9c6f-0d1e2f3a4b5c"


def _conflict(
    *, uuid: str, selected_branch: ConflictSelection | None = None, resolvable: bool = True
) -> EnrichedDiffConflict:
    return EnrichedDiffConflict(
        uuid=uuid,
        base_branch_action=DiffAction.UPDATED,
        base_branch_value="value of the default branch",
        diff_branch_action=DiffAction.UPDATED,
        diff_branch_value="value of the branch",
        selected_branch=selected_branch,
        resolvable=resolvable,
    )


async def _read(
    *, conflicts: list[tuple[str, EnrichedDiffConflict]], ancestor_schema: SchemaBranch
) -> SchemaConflictResolutions:
    reader = SchemaConflictResolutionReader(diff_reader=FakeBranchDiffReader(conflicts=conflicts))
    return await reader.read(branch=Branch(name=BRANCH_NAME), ancestor_schema=ancestor_schema)


@dataclass
class SelectionCase:
    name: str
    selected_branch: ConflictSelection
    expected: ConflictSide


SELECTION_CASES: list[SelectionCase] = [
    SelectionCase(
        name="resolved_for_the_branch", selected_branch=ConflictSelection.DIFF_BRANCH, expected=ConflictSide.BRANCH
    ),
    SelectionCase(
        name="resolved_for_the_default_branch",
        selected_branch=ConflictSelection.BASE_BRANCH,
        expected=ConflictSide.DEFAULT_BRANCH,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in SELECTION_CASES])
async def test_a_resolved_conflict_on_a_property_names_its_element_its_property_and_the_selected_side(
    test_case: SelectionCase, equivalence_base_schema: SchemaBranch
) -> None:
    attribute_id = schema_element_id(schema=equivalence_base_schema, kind=DEVICE, element_name="manufacturer")

    resolutions = await _read(
        conflicts=[
            (f"data/{attribute_id}/label/value", _conflict(uuid="c1", selected_branch=test_case.selected_branch))
        ],
        ancestor_schema=equivalence_base_schema,
    )

    assert resolutions.resolutions == (
        SchemaPropertyResolution(
            element=attribute_key(DEVICE, "manufacturer"), property_name="label", selected=test_case.expected
        ),
    )


@dataclass
class SchemaVertexCase:
    name: str
    kind: str
    element_name: str | None
    expected: SchemaElementKey


SCHEMA_VERTEX_CASES: list[SchemaVertexCase] = [
    SchemaVertexCase(name="node", kind=DEVICE, element_name=None, expected=kind_key(DEVICE)),
    SchemaVertexCase(name="generic", kind=INTERFACE, element_name=None, expected=kind_key(INTERFACE)),
    SchemaVertexCase(
        name="attribute", kind=INTERFACE, element_name="enabled", expected=attribute_key(INTERFACE, "enabled")
    ),
    SchemaVertexCase(
        name="relationship", kind=INTERFACE, element_name="device", expected=relationship_key(INTERFACE, "device")
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in SCHEMA_VERTEX_CASES])
async def test_the_element_of_a_conflict_is_the_kind_or_element_whose_vertex_the_conflict_is_on(
    test_case: SchemaVertexCase, equivalence_base_schema: SchemaBranch
) -> None:
    vertex_id = schema_element_id(
        schema=equivalence_base_schema, kind=test_case.kind, element_name=test_case.element_name
    )

    resolutions = await _read(
        conflicts=[
            (
                f"data/{vertex_id}/description/value",
                _conflict(uuid="c1", selected_branch=ConflictSelection.DIFF_BRANCH),
            )
        ],
        ancestor_schema=equivalence_base_schema,
    )

    assert resolutions.resolutions == (
        SchemaPropertyResolution(element=test_case.expected, property_name="description", selected=ConflictSide.BRANCH),
    )


async def test_a_conflict_that_is_not_resolved_has_no_selection(equivalence_base_schema: SchemaBranch) -> None:
    attribute_id = schema_element_id(schema=equivalence_base_schema, kind=DEVICE, element_name="manufacturer")

    resolutions = await _read(
        conflicts=[(f"data/{attribute_id}/kind/value", _conflict(uuid="c1"))],
        ancestor_schema=equivalence_base_schema,
    )

    assert resolutions.resolutions == (
        SchemaPropertyResolution(element=attribute_key(DEVICE, "manufacturer"), property_name="kind", selected=None),
    )


async def test_a_conflict_that_cannot_be_resolved_has_no_property_and_no_selection(
    equivalence_base_schema: SchemaBranch,
) -> None:
    attribute_id = schema_element_id(schema=equivalence_base_schema, kind=DEVICE, element_name="manufacturer")

    resolutions = await _read(
        conflicts=[
            (
                f"data/{attribute_id}",
                _conflict(uuid="c1", selected_branch=ConflictSelection.DIFF_BRANCH, resolvable=False),
            )
        ],
        ancestor_schema=equivalence_base_schema,
    )

    assert resolutions.resolutions == (
        SchemaPropertyResolution(element=attribute_key(DEVICE, "manufacturer"), property_name=None, selected=None),
    )


async def test_a_conflict_on_a_property_that_schema_processing_calculates_is_returned_as_any_other(
    equivalence_base_schema: SchemaBranch,
) -> None:
    generic_id = schema_element_id(schema=equivalence_base_schema, kind=INTERFACE)

    resolutions = await _read(
        conflicts=[
            (f"data/{generic_id}/used_by/value", _conflict(uuid="c1", selected_branch=ConflictSelection.BASE_BRANCH))
        ],
        ancestor_schema=equivalence_base_schema,
    )

    assert resolutions.resolutions == (
        SchemaPropertyResolution(
            element=kind_key(INTERFACE), property_name="used_by", selected=ConflictSide.DEFAULT_BRANCH
        ),
    )


async def test_a_conflict_on_a_node_that_is_not_a_schema_vertex_is_left_out(
    equivalence_base_schema: SchemaBranch,
) -> None:
    attribute_id = schema_element_id(schema=equivalence_base_schema, kind=DEVICE, element_name="manufacturer")

    resolutions = await _read(
        conflicts=[
            (f"data/{DATA_NODE_ID}/label/value", _conflict(uuid="c1", selected_branch=ConflictSelection.DIFF_BRANCH)),
            (f"data/{DATA_NODE_ID}", _conflict(uuid="c2", resolvable=False)),
            (f"data/{attribute_id}/label/value", _conflict(uuid="c3", selected_branch=ConflictSelection.DIFF_BRANCH)),
        ],
        ancestor_schema=equivalence_base_schema,
    )

    assert resolutions.resolutions == (
        SchemaPropertyResolution(
            element=attribute_key(DEVICE, "manufacturer"), property_name="label", selected=ConflictSide.BRANCH
        ),
    )


async def test_the_conflicts_are_read_from_the_diff_that_tracks_the_branch(
    equivalence_base_schema: SchemaBranch,
) -> None:
    diff_reader = FakeBranchDiffReader()
    reader = SchemaConflictResolutionReader(diff_reader=diff_reader)

    resolutions = await reader.read(branch=Branch(name=BRANCH_NAME), ancestor_schema=equivalence_base_schema)

    assert resolutions.resolutions == ()
    assert diff_reader.conflict_requests == [
        DiffRequest(diff_branch_name=BRANCH_NAME, tracking_id=BranchTrackingId(name=BRANCH_NAME))
    ]
    assert diff_reader.field_summary_requests == []


def _conflicts_on_three_properties(schema: SchemaBranch) -> list[tuple[str, EnrichedDiffConflict]]:
    device_id = schema_element_id(schema=schema, kind=DEVICE)
    attribute_id = schema_element_id(schema=schema, kind=DEVICE, element_name="manufacturer")
    relationship_id = schema_element_id(schema=schema, kind=INTERFACE, element_name="device")
    return [
        (f"data/{device_id}/label/value", _conflict(uuid="c1", selected_branch=ConflictSelection.DIFF_BRANCH)),
        (f"data/{attribute_id}/label/value", _conflict(uuid="c2", selected_branch=ConflictSelection.BASE_BRANCH)),
        (f"data/{attribute_id}/kind/value", _conflict(uuid="c3")),
        (f"data/{relationship_id}", _conflict(uuid="c4", resolvable=False)),
    ]


async def test_the_hash_is_the_same_for_the_same_resolutions_read_in_another_order(
    equivalence_base_schema: SchemaBranch,
) -> None:
    conflicts = _conflicts_on_three_properties(schema=equivalence_base_schema)

    in_order = await _read(conflicts=conflicts, ancestor_schema=equivalence_base_schema)
    reversed_order = await _read(conflicts=list(reversed(conflicts)), ancestor_schema=equivalence_base_schema)

    assert len(in_order.resolutions) == len(conflicts)
    assert in_order.resolutions == reversed_order.resolutions
    assert in_order.hash() == reversed_order.hash()
    assert in_order.hash() == SchemaConflictResolutions(resolutions=tuple(reversed(in_order.resolutions))).hash()


async def test_the_hash_changes_when_a_conflict_is_resolved_for_another_side(
    equivalence_base_schema: SchemaBranch,
) -> None:
    conflicts = _conflicts_on_three_properties(schema=equivalence_base_schema)
    path, conflict = conflicts[0]
    resolved_for_the_default_branch = [
        (path, _conflict(uuid=conflict.uuid, selected_branch=ConflictSelection.BASE_BRANCH)),
        *conflicts[1:],
    ]
    path, conflict = conflicts[2]
    newly_resolved = [
        *conflicts[:2],
        (path, _conflict(uuid=conflict.uuid, selected_branch=ConflictSelection.DIFF_BRANCH)),
        conflicts[3],
    ]

    hashes = {
        (await _read(conflicts=variant, ancestor_schema=equivalence_base_schema)).hash()
        for variant in (conflicts, resolved_for_the_default_branch, newly_resolved, [])
    }

    assert len(hashes) == 4
