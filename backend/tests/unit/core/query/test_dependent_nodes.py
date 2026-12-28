from dataclasses import dataclass

import pytest

from infrahub.core.query.dependent_nodes import MAX_PEER_EDGES_WITHOUT_NAME_COUNT, DependentNodesStartCounts


@dataclass
class StartFromPeersTestCase:
    name: str
    counts: DependentNodesStartCounts
    expected: bool


START_FROM_PEERS_TEST_CASES: list[StartFromPeersTestCase] = [
    StartFromPeersTestCase(
        name="half_the_edges_of_the_kind",
        counts=DependentNodesStartCounts(peer_edges=50, kind_edges=100, name_edges=0),
        expected=True,
    ),
    StartFromPeersTestCase(
        name="more_than_half_the_edges_of_the_kind",
        counts=DependentNodesStartCounts(peer_edges=51, kind_edges=100, name_edges=0),
        expected=False,
    ),
    StartFromPeersTestCase(
        name="most_edges_that_need_no_count_of_the_name",
        counts=DependentNodesStartCounts(
            peer_edges=MAX_PEER_EDGES_WITHOUT_NAME_COUNT, kind_edges=3 * MAX_PEER_EDGES_WITHOUT_NAME_COUNT, name_edges=0
        ),
        expected=True,
    ),
    StartFromPeersTestCase(
        name="many_edges_and_few_with_the_name",
        counts=DependentNodesStartCounts(peer_edges=240_000, kind_edges=600_000, name_edges=100),
        expected=False,
    ),
    StartFromPeersTestCase(
        name="many_edges_and_more_with_the_name",
        counts=DependentNodesStartCounts(peer_edges=38_000, kind_edges=255_000, name_edges=480_000),
        expected=True,
    ),
    StartFromPeersTestCase(
        name="many_edges_and_a_kind_with_few",
        counts=DependentNodesStartCounts(peer_edges=51_000, kind_edges=5_000, name_edges=480_000),
        expected=False,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in START_FROM_PEERS_TEST_CASES])
def test_start_from_peers(test_case: StartFromPeersTestCase) -> None:
    assert test_case.counts.start_from_peers is test_case.expected
