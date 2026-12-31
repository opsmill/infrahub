from dataclasses import dataclass

import pytest

from infrahub.core.query.dependent_nodes import MAX_PEER_EDGES_WITHOUT_NAME_COUNT, DependentNodesStartCounts


@dataclass
class StartFromPeersTestCase:
    name: str
    counts: DependentNodesStartCounts
    peers_beat_kind: bool
    name_count_limit: int


START_FROM_PEERS_TEST_CASES: list[StartFromPeersTestCase] = [
    StartFromPeersTestCase(
        name="half_the_edges_of_the_kind",
        counts=DependentNodesStartCounts(peer_edges=50, kind_edges=100),
        peers_beat_kind=True,
        name_count_limit=0,
    ),
    StartFromPeersTestCase(
        name="more_than_half_the_edges_of_the_kind",
        counts=DependentNodesStartCounts(peer_edges=51, kind_edges=100),
        peers_beat_kind=False,
        name_count_limit=0,
    ),
    StartFromPeersTestCase(
        name="most_edges_that_need_no_count_of_the_name",
        counts=DependentNodesStartCounts(
            peer_edges=MAX_PEER_EDGES_WITHOUT_NAME_COUNT, kind_edges=3 * MAX_PEER_EDGES_WITHOUT_NAME_COUNT
        ),
        peers_beat_kind=True,
        name_count_limit=0,
    ),
    StartFromPeersTestCase(
        name="just_above_threshold_with_half_the_edges_of_the_kind",
        counts=DependentNodesStartCounts(
            peer_edges=MAX_PEER_EDGES_WITHOUT_NAME_COUNT + 1,
            kind_edges=2 * (MAX_PEER_EDGES_WITHOUT_NAME_COUNT + 1),
        ),
        peers_beat_kind=True,
        name_count_limit=MAX_PEER_EDGES_WITHOUT_NAME_COUNT + 1,
    ),
    StartFromPeersTestCase(
        name="many_edges_and_a_kind_with_more",
        counts=DependentNodesStartCounts(peer_edges=240_000, kind_edges=600_000),
        peers_beat_kind=True,
        name_count_limit=240_000,
    ),
    StartFromPeersTestCase(
        name="many_edges_and_a_kind_with_few",
        counts=DependentNodesStartCounts(peer_edges=51_000, kind_edges=5_000),
        peers_beat_kind=False,
        name_count_limit=0,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in START_FROM_PEERS_TEST_CASES])
def test_start_from_peers(test_case: StartFromPeersTestCase) -> None:
    assert test_case.counts.peers_beat_kind is test_case.peers_beat_kind
    assert test_case.counts.name_count_limit == test_case.name_count_limit
