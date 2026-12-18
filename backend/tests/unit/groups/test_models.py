from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.groups.models import RequestGraphQLQueryGroupUpdate


@dataclass
class FlowRunTagsTestCase:
    name: str
    subscribers: list[str]
    expected: list[str]


FLOW_RUN_TAGS_TEST_CASES = [
    FlowRunTagsTestCase(name="no_subscriber", subscribers=[], expected=["infrahub.app/branch/main"]),
    FlowRunTagsTestCase(
        name="one_subscriber",
        subscribers=["node-1"],
        expected=["infrahub.app/branch/main", "infrahub.app/node/node-1"],
    ),
    FlowRunTagsTestCase(
        name="several_subscribers", subscribers=["node-1", "node-2"], expected=["infrahub.app/branch/main"]
    ),
]


@pytest.mark.parametrize("case", FLOW_RUN_TAGS_TEST_CASES, ids=lambda case: case.name)
def test_flow_run_tags(case: FlowRunTagsTestCase) -> None:
    model = RequestGraphQLQueryGroupUpdate(
        branch="main",
        query_name="query01",
        query_id="query-id",
        related_node_ids=[],
        subscribers=case.subscribers,
        params={},
    )

    assert model.flow_run_tags == case.expected
