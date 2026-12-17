import pytest

from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.ownership.models import (
    NODE_HOLDER,
    NODE_TARGET_HOLDER,
    NODE_TARGET_SOURCES_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
)

ATTRIBUTE_HOLDER = HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="name")
FIELD_SET_HOLDER = HolderKey(vertex=HolderVertex.FIELD_SET, identifier="device__interface", direction="outbound")


@pytest.mark.parametrize(
    "holder",
    [
        pytest.param(NODE_HOLDER, id="node"),
        pytest.param(ATTRIBUTE_HOLDER, id="attribute"),
        pytest.param(FIELD_SET_HOLDER, id="field_set"),
        pytest.param(NODE_HOLDER.sources(), id="node_sources"),
        pytest.param(ATTRIBUTE_HOLDER.sources(), id="attribute_sources"),
        pytest.param(FIELD_SET_HOLDER.sources(), id="field_set_sources"),
    ],
)
def test_given_holder_gives_its_list_back_to_the_same_holder(holder: HolderKey) -> None:
    given = holder.given()

    assert given.vertex == HolderVertex.TARGET_SET
    assert given.holds == holder.holds
    assert given.receiving() == holder


@pytest.mark.parametrize(
    ("holder", "edge_type", "is_attribute"),
    [
        pytest.param(NODE_HOLDER.sources(), DatabaseEdgeType.HAS_SOURCE, False, id="node_sources"),
        pytest.param(ATTRIBUTE_HOLDER, DatabaseEdgeType.HAS_OWNER, True, id="attribute_owners"),
        pytest.param(ATTRIBUTE_HOLDER.sources(), DatabaseEdgeType.HAS_SOURCE, True, id="attribute_sources"),
        pytest.param(FIELD_SET_HOLDER.sources(), DatabaseEdgeType.HAS_SOURCE, False, id="field_set_sources"),
    ],
)
def test_holder_gives_the_edge_type_of_its_list(
    holder: HolderKey, edge_type: DatabaseEdgeType, is_attribute: bool
) -> None:
    assert holder.edge_type == edge_type
    assert holder.is_attribute is is_attribute


def test_target_set_holds_owners_and_sources() -> None:
    assert NODE_TARGET_HOLDER.sources() == NODE_TARGET_SOURCES_HOLDER
    assert NODE_TARGET_SOURCES_HOLDER.edge_type == DatabaseEdgeType.HAS_SOURCE
    assert HolderKey(vertex=HolderVertex.TARGET_SET, holds=HolderList.SOURCES, attribute="name").receiving() == (
        ATTRIBUTE_HOLDER.sources()
    )
