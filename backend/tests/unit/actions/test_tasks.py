from typing import Any, override

from infrahub_sdk import Config, InfrahubClient
from infrahub_sdk.constants import Priority
from infrahub_sdk.node import InfrahubNode
from infrahub_sdk.schema import NodeSchemaAPI, SchemaRootAPI
from infrahub_sdk.timestamp import Timestamp

from infrahub.actions.tasks import _get_targets

BRANCH = "main"
KIND = "TestDevice"
FOUND_ID = "device-found"
MISSING_ID = "device-missing"


class CannedFiltersClient(InfrahubClient):
    """Answers every GraphQL query with the same nodes of one kind."""

    def __init__(self, node_ids: list[str]) -> None:
        super().__init__(config=Config(address="http://mock"))
        self.schema.set_cache(
            SchemaRootAPI(nodes=[NodeSchemaAPI(name="Device", namespace="Test")]),
            branch=BRANCH,
        )
        self._node_ids = node_ids

    @override
    async def execute_graphql(
        self,
        query: str,
        variables: dict | None = None,
        branch_name: str | None = None,
        at: str | Timestamp | None = None,
        timeout: int | None = None,
        tracker: str | None = None,
        operation_name: str | None = None,
        priority: Priority | None = None,
    ) -> dict:
        edges = [{"node": {"id": node_id, "__typename": KIND}} for node_id in self._node_ids]
        return {KIND: {"count": len(edges), "edges": edges}}


def _target(node_id: str) -> dict[str, Any]:
    return {"node": {"id": node_id, "__typename": KIND}}


async def test_get_targets_maps_ids_the_server_does_not_return_to_none() -> None:
    client = CannedFiltersClient(node_ids=[FOUND_ID])

    result = await _get_targets(branch_name=BRANCH, targets=[_target(FOUND_ID), _target(MISSING_ID)], client=client)

    assert result.keys() == {KIND}
    assert result[KIND].keys() == {FOUND_ID, MISSING_ID}
    found = result[KIND][FOUND_ID]
    assert isinstance(found, InfrahubNode)
    assert found.id == FOUND_ID
    assert result[KIND][MISSING_ID] is None
