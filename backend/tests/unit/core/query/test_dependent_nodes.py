from dataclasses import dataclass

import pytest

from infrahub.core.query.dependent_nodes import MAX_COUNTED_RELATIONSHIPS, DependentNodesStartCounts


@dataclass
class StartFromPeersTestCase:
    name: str
    counts: DependentNodesStartCounts
    expected: bool


START_FROM_PEERS_TEST_CASES: list[StartFromPeersTestCase] = [
    StartFromPeersTestCase(
        name="half_the_edges_of_the_other_start",
        counts=DependentNodesStartCounts(peer_edges=50, kind_edges=100, named_relationships=100),
        expected=True,
    ),
    StartFromPeersTestCase(
        name="more_than_half_the_edges_of_the_other_start",
        counts=DependentNodesStartCounts(peer_edges=51, kind_edges=100, named_relationships=100),
        expected=False,
    ),
    StartFromPeersTestCase(
        name="kind_with_few_edges_and_a_name_that_other_kinds_use",
        counts=DependentNodesStartCounts(
            peer_edges=51_000, kind_edges=5_000, named_relationships=MAX_COUNTED_RELATIONSHIPS
        ),
        expected=False,
    ),
    StartFromPeersTestCase(
        name="kind_with_many_edges_and_few_with_the_name",
        counts=DependentNodesStartCounts(peer_edges=240_000, kind_edges=600_000, named_relationships=50),
        expected=False,
    ),
    StartFromPeersTestCase(
        name="more_relationships_with_the_name_than_the_count_reads",
        counts=DependentNodesStartCounts(
            peer_edges=36_000, kind_edges=250_000, named_relationships=MAX_COUNTED_RELATIONSHIPS
        ),
        expected=True,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in START_FROM_PEERS_TEST_CASES])
def test_start_from_peers(test_case: StartFromPeersTestCase) -> None:
    assert test_case.counts.start_from_peers is test_case.expected
