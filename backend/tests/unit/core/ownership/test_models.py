import pytest

from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.ownership.models import (
    NODE_HOLDER,
    NODE_TARGET_HOLDER,
    NODE_TARGET_SOURCES_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
    Owner,
    OwnerOrigin,
    OwnerState,
    ResolvedOwnership,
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


def _ownership(*owners: Owner) -> ResolvedOwnership:
    return ResolvedOwnership(state=OwnerState.OWNERS, owners=owners, origin=OwnerOrigin.SELF, origin_node_id="device")


def test_live_owner_ids_leave_out_the_deleted_owners_and_keep_the_order() -> None:
    ownership = _ownership(
        Owner(id="group-c", liveness=True), Owner(id="group-a", liveness=False), Owner(id="group-b", liveness=True)
    )

    assert ownership.owner_ids == ("group-c", "group-a", "group-b")
    assert ownership.live_owner_ids == ("group-c", "group-b")


def test_live_owner_ids_need_the_liveness_only_when_there_is_an_owner() -> None:
    assert _ownership().live_owner_ids == ()

    not_read = _ownership(Owner(id="group-a"))
    assert not_read.owner_ids == ("group-a",)
    with pytest.raises(ValueError, match=r"^The liveness of the owner group-a was not read$"):
        _ = not_read.live_owner_ids
