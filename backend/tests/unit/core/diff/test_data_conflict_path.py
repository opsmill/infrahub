from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.diff.model.path import DataConflictPath

NODE_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
PEER_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"


@dataclass(frozen=True)
class DataConflictPathCase:
    name: str
    path: str
    expected: DataConflictPath | None


DATA_CONFLICT_PATH_CASES: list[DataConflictPathCase] = [
    DataConflictPathCase(
        name="conflict_on_a_node",
        path=f"data/{NODE_ID}",
        expected=DataConflictPath(node_id=NODE_ID, field_name=None),
    ),
    DataConflictPathCase(
        name="conflict_on_the_value_of_an_attribute",
        path=f"data/{NODE_ID}/height/value",
        expected=DataConflictPath(node_id=NODE_ID, field_name="height"),
    ),
    DataConflictPathCase(
        name="conflict_on_a_property_of_an_attribute",
        path=f"data/{NODE_ID}/height/property/IS_PROTECTED",
        expected=DataConflictPath(node_id=NODE_ID, field_name="height"),
    ),
    DataConflictPathCase(
        name="conflict_on_the_peer_of_a_relationship_of_cardinality_one",
        path=f"data/{NODE_ID}/manufacturer/peer",
        expected=DataConflictPath(node_id=NODE_ID, field_name="manufacturer"),
    ),
    DataConflictPathCase(
        name="conflict_on_a_property_of_a_relationship_with_its_peer",
        path=f"data/{NODE_ID}/tags/{PEER_ID}/property/IS_VISIBLE",
        expected=DataConflictPath(node_id=NODE_ID, field_name="tags"),
    ),
    DataConflictPathCase(name="path_of_the_schema", path=f"schema/{NODE_ID}/height", expected=None),
    DataConflictPathCase(name="data_without_a_node", path="data", expected=None),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in DATA_CONFLICT_PATH_CASES])
def test_data_conflict_path_names_the_node_and_the_field_of_the_path(test_case: DataConflictPathCase) -> None:
    assert DataConflictPath.parse(test_case.path) == test_case.expected
