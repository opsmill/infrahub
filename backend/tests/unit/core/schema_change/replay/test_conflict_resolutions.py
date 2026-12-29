from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.diff.model.path import ConflictSelection, DataConflictPath
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.replay.conflict_resolutions import (
    ConflictSide,
    SchemaConflictResolutions,
    SchemaConflictSelection,
    SchemaConflictSelections,
    SchemaPropertyResolution,
)
from tests.unit.core.schema_change.helpers import schema_element_id
from tests.unit.core.schema_change.replay.helpers import (
    attribute_key,
    kind_key,
    relationship_key,
)

if TYPE_CHECKING:
    from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey

DEVICE = "TestingDevice"
INTERFACE = "TestingInterface"
DATA_NODE_ID = "8a1f5c0e-3b7d-4e2a-9c6f-0d1e2f3a4b5c"


def _choice(
    path: str, selected: ConflictSelection | None = None, *, resolvable: bool = True
) -> SchemaConflictSelection:
    parsed = DataConflictPath.parse(path)
    assert parsed is not None
    return SchemaConflictSelection(path=parsed, selected=selected, resolvable=resolvable)


def _resolve(*, conflicts: list[SchemaConflictSelection], ancestor_schema: SchemaBranch) -> SchemaConflictResolutions:
    return SchemaConflictSelections(selections=tuple(conflicts)).resolve(ancestor_schema=ancestor_schema)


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
def test_a_resolved_conflict_on_a_property_names_its_element_its_property_and_the_selected_side(
    test_case: SelectionCase, equivalence_base_schema: SchemaBranch
) -> None:
    attribute_id = schema_element_id(schema=equivalence_base_schema, kind=DEVICE, element_name="manufacturer")

    resolutions = _resolve(
        conflicts=[_choice(f"data/{attribute_id}/label/value", selected=test_case.selected_branch)],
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
def test_the_element_of_a_conflict_is_the_kind_or_element_whose_vertex_the_conflict_is_on(
    test_case: SchemaVertexCase, equivalence_base_schema: SchemaBranch
) -> None:
    vertex_id = schema_element_id(
        schema=equivalence_base_schema, kind=test_case.kind, element_name=test_case.element_name
    )

    resolutions = _resolve(
        conflicts=[_choice(f"data/{vertex_id}/description/value", selected=ConflictSelection.DIFF_BRANCH)],
        ancestor_schema=equivalence_base_schema,
    )

    assert resolutions.resolutions == (
        SchemaPropertyResolution(element=test_case.expected, property_name="description", selected=ConflictSide.BRANCH),
    )


def test_a_conflict_that_is_not_resolved_has_no_selection(equivalence_base_schema: SchemaBranch) -> None:
    attribute_id = schema_element_id(schema=equivalence_base_schema, kind=DEVICE, element_name="manufacturer")

    resolutions = _resolve(
        conflicts=[_choice(f"data/{attribute_id}/kind/value")],
        ancestor_schema=equivalence_base_schema,
    )

    assert resolutions.resolutions == (
        SchemaPropertyResolution(element=attribute_key(DEVICE, "manufacturer"), property_name="kind", selected=None),
    )


def test_a_conflict_that_cannot_be_resolved_has_no_property_and_no_selection(
    equivalence_base_schema: SchemaBranch,
) -> None:
    attribute_id = schema_element_id(schema=equivalence_base_schema, kind=DEVICE, element_name="manufacturer")

    resolutions = _resolve(
        conflicts=[_choice(f"data/{attribute_id}", selected=ConflictSelection.DIFF_BRANCH, resolvable=False)],
        ancestor_schema=equivalence_base_schema,
    )

    assert resolutions.resolutions == (
        SchemaPropertyResolution(element=attribute_key(DEVICE, "manufacturer"), property_name=None, selected=None),
    )


def test_a_conflict_on_a_property_that_schema_processing_calculates_is_returned_as_any_other(
    equivalence_base_schema: SchemaBranch,
) -> None:
    generic_id = schema_element_id(schema=equivalence_base_schema, kind=INTERFACE)

    resolutions = _resolve(
        conflicts=[_choice(f"data/{generic_id}/used_by/value", selected=ConflictSelection.BASE_BRANCH)],
        ancestor_schema=equivalence_base_schema,
    )

    assert resolutions.resolutions == (
        SchemaPropertyResolution(
            element=kind_key(INTERFACE), property_name="used_by", selected=ConflictSide.DEFAULT_BRANCH
        ),
    )


def test_a_conflict_on_a_node_that_is_not_a_schema_vertex_is_left_out(
    equivalence_base_schema: SchemaBranch,
) -> None:
    attribute_id = schema_element_id(schema=equivalence_base_schema, kind=DEVICE, element_name="manufacturer")

    resolutions = _resolve(
        conflicts=[
            _choice(f"data/{DATA_NODE_ID}/label/value", selected=ConflictSelection.DIFF_BRANCH),
            _choice(f"data/{DATA_NODE_ID}", resolvable=False),
            _choice(f"data/{attribute_id}/label/value", selected=ConflictSelection.DIFF_BRANCH),
        ],
        ancestor_schema=equivalence_base_schema,
    )

    assert resolutions.resolutions == (
        SchemaPropertyResolution(
            element=attribute_key(DEVICE, "manufacturer"), property_name="label", selected=ConflictSide.BRANCH
        ),
    )


def _conflicts_on_three_properties(schema: SchemaBranch) -> list[SchemaConflictSelection]:
    device_id = schema_element_id(schema=schema, kind=DEVICE)
    attribute_id = schema_element_id(schema=schema, kind=DEVICE, element_name="manufacturer")
    relationship_id = schema_element_id(schema=schema, kind=INTERFACE, element_name="device")
    return [
        _choice(f"data/{device_id}/label/value", selected=ConflictSelection.DIFF_BRANCH),
        _choice(f"data/{attribute_id}/label/value", selected=ConflictSelection.BASE_BRANCH),
        _choice(f"data/{attribute_id}/kind/value"),
        _choice(f"data/{relationship_id}", resolvable=False),
    ]


def test_the_hash_is_the_same_for_the_same_resolutions_read_in_another_order(
    equivalence_base_schema: SchemaBranch,
) -> None:
    conflicts = _conflicts_on_three_properties(schema=equivalence_base_schema)

    in_order = _resolve(conflicts=conflicts, ancestor_schema=equivalence_base_schema)
    reversed_order = _resolve(conflicts=list(reversed(conflicts)), ancestor_schema=equivalence_base_schema)

    assert len(in_order.resolutions) == len(conflicts)
    assert in_order.resolutions == reversed_order.resolutions
    assert in_order.hash() == reversed_order.hash()
    assert in_order.hash() == SchemaConflictResolutions(resolutions=tuple(reversed(in_order.resolutions))).hash()


def test_the_hash_changes_when_a_conflict_is_resolved_for_another_side(
    equivalence_base_schema: SchemaBranch,
) -> None:
    conflicts = _conflicts_on_three_properties(schema=equivalence_base_schema)
    resolved_for_the_default_branch = [
        replace(conflicts[0], selected=ConflictSelection.BASE_BRANCH),
        *conflicts[1:],
    ]
    newly_resolved = [
        *conflicts[:2],
        replace(conflicts[2], selected=ConflictSelection.DIFF_BRANCH),
        conflicts[3],
    ]

    hashes = {
        (_resolve(conflicts=variant, ancestor_schema=equivalence_base_schema)).hash()
        for variant in (conflicts, resolved_for_the_default_branch, newly_resolved, [])
    }

    assert len(hashes) == 4


def test_a_conflict_only_on_the_ancestor_is_resolved_but_excluded_from_the_current_hash(
    equivalence_base_schema: SchemaBranch,
) -> None:
    element_id = schema_element_id(schema=equivalence_base_schema, kind=DEVICE)
    selections = SchemaConflictSelections(
        selections=(_choice(f"data/{element_id}/label/value", selected=ConflictSelection.DIFF_BRANCH),)
    )
    current = SchemaBranch(cache={}, name="current")

    (resolution,) = selections.resolve(ancestor_schema=equivalence_base_schema).resolutions

    assert resolution.selected is ConflictSide.BRANCH
    assert selections.hash(branch_schema=current, default_branch_schema=current) == SchemaConflictResolutions().hash()
