from __future__ import annotations

from infrahub.core.schema_change.failing_node_filter import (
    FailingNodeOfViewer,
    FailingNodesOfViewer,
    ViewableFailingNode,
    ViewableFailingNodes,
)
from infrahub.core.schema_change.history_reader import StoredFailingNodes

TAG_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
HIDDEN_TAG_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
LABEL_ID = "18a2cd60-3333-4a6b-9c3d-2e4f6a8b0c1d"
MISSING_ID = "18a2cd60-4444-4a6b-9c3d-2e4f6a8b0c1d"

VIEWABLE = ViewableFailingNodes(
    nodes={
        TAG_ID: ViewableFailingNode(kind="TestingTag", display_label="tag-1"),
        LABEL_ID: ViewableFailingNode(kind="TestingLabel", display_label=None),
    }
)


def test_a_validation_returns_its_viewable_nodes_in_their_stored_order_and_counts_every_other_node_as_hidden() -> None:
    stored = StoredFailingNodes(
        total=6,
        node_ids=(LABEL_ID, HIDDEN_TAG_ID, MISSING_ID, TAG_ID),
        details=("", "tag-2 is duplicated", "removed", "tag-1 is duplicated"),
    )

    of_viewer = VIEWABLE.of_validation(stored=stored)

    assert of_viewer == FailingNodesOfViewer(
        total=6,
        nodes=(
            FailingNodeOfViewer(id=LABEL_ID, kind="TestingLabel", display_label=None, detail=None),
            FailingNodeOfViewer(id=TAG_ID, kind="TestingTag", display_label="tag-1", detail="tag-1 is duplicated"),
        ),
        hidden_count=2,
    )


def test_a_validation_whose_nodes_the_viewer_cannot_view_returns_no_node_and_its_totals() -> None:
    stored = StoredFailingNodes(total=3, node_ids=(HIDDEN_TAG_ID, MISSING_ID), details=("", ""))

    of_viewer = VIEWABLE.of_validation(stored=stored)

    assert of_viewer == FailingNodesOfViewer(total=3, nodes=(), hidden_count=2)
