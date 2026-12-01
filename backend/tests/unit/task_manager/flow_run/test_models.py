from datetime import datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError as PydanticValidationError

from infrahub.exceptions import ValidationError
from infrahub.task_manager.flow_run.models import FlowRunQueryCriteria, RelatedNodesInfo


class TestRelatedNodesInfo:
    def test_add_node_registers_in_nodes_and_flow(self) -> None:
        info = RelatedNodesInfo()
        flow_id = uuid4()

        info.add_node(flow_id=flow_id, node_id="node-1")
        info.nodes["node-1"].kind = "TestThing"

        assert info.get_related_nodes(flow_id=flow_id) == [info.nodes["node-1"]]
        assert info.nodes["node-1"].id == "node-1"

    def test_add_nodes_registers_all(self) -> None:
        info = RelatedNodesInfo()
        flow_id = uuid4()

        info.add_nodes(flow_id=flow_id, node_ids=["node-1", "node-2"])
        info.nodes["node-1"].kind = "TestThing"
        info.nodes["node-2"].kind = "TestThing"

        assert [node.id for node in info.get_related_nodes(flow_id=flow_id)] == ["node-1", "node-2"]

    def test_same_node_id_is_shared_across_flows(self) -> None:
        info = RelatedNodesInfo()
        flow_a = uuid4()
        flow_b = uuid4()

        info.add_node(flow_id=flow_a, node_id="shared")
        info.add_node(flow_id=flow_b, node_id="shared")
        info.nodes["shared"].kind = "TestThing"

        assert info.get_unique_related_node_ids() == ["shared"]
        assert info.get_related_nodes(flow_id=flow_a)[0] is info.get_related_nodes(flow_id=flow_b)[0]

    def test_adding_same_node_twice_keeps_single_entry(self) -> None:
        info = RelatedNodesInfo()
        flow_id = uuid4()

        info.add_node(flow_id=flow_id, node_id="node-1")
        info.add_node(flow_id=flow_id, node_id="node-1")
        info.nodes["node-1"].kind = "TestThing"

        assert info.get_unique_related_node_ids() == ["node-1"]
        assert len(info.get_related_nodes(flow_id=flow_id)) == 1

    def test_get_related_nodes_empty_for_unknown_flow(self) -> None:
        info = RelatedNodesInfo()

        assert info.get_related_nodes(flow_id=uuid4()) == []

    def test_get_first_related_node(self) -> None:
        info = RelatedNodesInfo()
        flow_id = uuid4()
        info.add_nodes(flow_id=flow_id, node_ids=["first", "second"])
        info.nodes["first"].kind = "TestThing"
        info.nodes["second"].kind = "TestThing"

        first = info.get_first_related_node(flow_id=flow_id)

        assert first is not None
        assert first.id == "first"

    def test_get_first_related_node_none_when_absent(self) -> None:
        info = RelatedNodesInfo()

        assert info.get_first_related_node(flow_id=uuid4()) is None

    def test_get_related_nodes_as_dict(self) -> None:
        info = RelatedNodesInfo()
        flow_id = uuid4()
        info.add_node(flow_id=flow_id, node_id="node-1")
        info.nodes["node-1"].kind = "TestThing"

        assert info.get_related_nodes_as_dict(flow_id=flow_id) == [{"id": "node-1", "kind": "TestThing"}]

    def test_get_related_nodes_as_dict_empty_for_unknown_flow(self) -> None:
        info = RelatedNodesInfo()

        assert info.get_related_nodes_as_dict(flow_id=uuid4()) == []

    def test_get_related_nodes_omits_unresolvable_kind(self) -> None:
        """A stale flow-run tag can name a node that no longer resolves, leaving its kind unset.

        The non-nullable ``TaskRelatedNode.kind`` GraphQL field cannot render such an entry, so the
        accessors omit it and the task is returned without it rather than failing outright.
        """
        info = RelatedNodesInfo()
        flow_id = uuid4()
        info.add_nodes(flow_id=flow_id, node_ids=["resolved", "stale"])
        info.nodes["resolved"].kind = "TestThing"

        assert [node.id for node in info.get_related_nodes(flow_id=flow_id)] == ["resolved"]
        assert info.get_related_nodes_as_dict(flow_id=flow_id) == [{"id": "resolved", "kind": "TestThing"}]
        assert info.get_first_related_node(flow_id=flow_id) is info.nodes["resolved"]

    def test_get_unique_related_node_ids_keeps_unresolved_kind(self) -> None:
        """Enrichment resolves kinds from this list, so it must stay unfiltered."""
        info = RelatedNodesInfo()
        flow_id = uuid4()
        info.add_nodes(flow_id=flow_id, node_ids=["resolved", "stale"])
        info.nodes["resolved"].kind = "TestThing"

        assert info.get_unique_related_node_ids() == ["resolved", "stale"]


class TestFlowRunQueryCriteria:
    def test_limit_above_the_prefect_maximum_raises_validation_error(self) -> None:
        with pytest.raises(ValidationError, match=r"^limit cannot be greater than 200$"):
            FlowRunQueryCriteria(limit=201)

    def test_limit_at_the_prefect_maximum_is_accepted(self) -> None:
        assert FlowRunQueryCriteria(limit=200).limit == 200

    def test_expected_start_after_requires_a_timezone(self) -> None:
        with pytest.raises(PydanticValidationError, match=r"expected_start_after must include a timezone"):
            FlowRunQueryCriteria(expected_start_after=datetime(2026, 12, 1, 10, 0))  # noqa: DTZ001

    def test_expected_start_before_requires_a_timezone(self) -> None:
        with pytest.raises(PydanticValidationError, match=r"expected_start_before must include a timezone"):
            FlowRunQueryCriteria(expected_start_before=datetime(2026, 12, 1, 10, 0))  # noqa: DTZ001
