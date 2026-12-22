from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import ComputedAttributeKind, InfrahubKind
from infrahub.core.node import Node
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from infrahub.core.schema.computed_attribute import ComputedAttribute
from tests.helpers.file_repo import FileRepo
from tests.helpers.schema import WIDGET, load_schema
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sdk import InfrahubClient

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from tests.adapters.message_bus import BusSimulator

RECOMPUTE_COMPUTED_ATTRIBUTE_MUTATION = """
mutation Recompute($kind: String!, $attribute: String!, $node_ids: [String!]) {
  InfrahubRecomputeComputedAttribute(data: {kind: $kind, attribute: $attribute, node_ids: $node_ids}) {
    ok
  }
}
"""

GADGET_KIND = "TestingGadget"


def _tall_attribute(*, computed: bool) -> AttributeSchema:
    return AttributeSchema(
        name="is_tall",
        kind="Boolean",
        optional=True,
        read_only=computed,
        computed_attribute=ComputedAttribute(kind=ComputedAttributeKind.TRANSFORM_PYTHON, transform="GadgetIsTall")
        if computed
        else None,
    )


def _widget_schema() -> NodeSchema:
    widget = deepcopy(WIDGET)
    widget.attributes.append(
        AttributeSchema(
            name="is_tall",
            kind="Boolean",
            optional=True,
            read_only=True,
            computed_attribute=ComputedAttribute(kind=ComputedAttributeKind.TRANSFORM_PYTHON, transform="WidgetIsTall"),
        )
    )
    return widget


def _gadget_schema(*, computed: bool) -> NodeSchema:
    gadget = deepcopy(WIDGET)
    gadget.name = "Gadget"
    gadget.attributes.append(_tall_attribute(computed=computed))
    return gadget


class TestBooleanPythonComputedAttribute(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def data(
        self,
        db: InfrahubDatabase,
        initialize_registry: None,
        client: InfrahubClient,
        default_branch: Branch,
        bus_simulator: BusSimulator,
        prefect_test_fixture: None,
        git_repos_source_dir_module_scope: Path,
    ) -> None:
        # Gadget starts as a plain Boolean holding values, to be converted in place later.
        await load_schema(
            db, schema=SchemaRoot(nodes=[_widget_schema(), _gadget_schema(computed=False)]), update_db=True
        )
        for name, height in [("short", 2), ("tall", 8)]:
            gadget = await Node.init(db=db, schema=GADGET_KIND)
            await gadget.new(db=db, name=name, height=height, is_tall=True)
            await gadget.save(db=db)

        FileRepo(name="computed-attributes-boolean", sources_directory=git_repos_source_dir_module_scope)
        client_repository = await client.create(
            kind=InfrahubKind.REPOSITORY,
            data={
                "name": "computed-attributes-boolean",
                "location": f"{git_repos_source_dir_module_scope}/computed-attributes-boolean",
            },
            branch=default_branch.name,
        )
        await client_repository.save()

    async def _recompute(self, client: InfrahubClient, kind: str, node_ids: list[str]) -> None:
        response = await client.execute_graphql(
            query=RECOMPUTE_COMPUTED_ATTRIBUTE_MUTATION,
            variables={"kind": kind, "attribute": "is_tall", "node_ids": node_ids},
        )
        assert response["InfrahubRecomputeComputedAttribute"]["ok"]

    async def test_python_transform_bool_is_stored_as_boolean(
        self, data: None, client: InfrahubClient, default_branch: Branch
    ) -> None:
        short = await client.create(kind=WIDGET.kind, name="short", height=2)
        await short.save()
        tall = await client.create(kind=WIDGET.kind, name="tall", height=8)
        await tall.save()

        await self._recompute(client=client, kind=WIDGET.kind, node_ids=[short.id, tall.id])

        short = await client.get(kind=WIDGET.kind, id=short.id)
        tall = await client.get(kind=WIDGET.kind, id=tall.id)
        assert short.is_tall.value is False
        assert tall.is_tall.value is True

        short.height.value = 9
        await short.save()
        await self._recompute(client=client, kind=WIDGET.kind, node_ids=[short.id])

        short = await client.get(kind=WIDGET.kind, id=short.id)
        assert short.is_tall.value is True

    async def test_manual_boolean_converts_in_place_to_computed(
        self, data: None, db: InfrahubDatabase, client: InfrahubClient, default_branch: Branch
    ) -> None:
        before = {node.name.value: node.is_tall.value for node in await client.all(kind=GADGET_KIND)}
        assert before == {"short": True, "tall": True}

        await load_schema(db, schema=SchemaRoot(nodes=[_gadget_schema(computed=True)]), update_db=True)

        gadgets = await client.all(kind=GADGET_KIND)
        await self._recompute(client=client, kind=GADGET_KIND, node_ids=[node.id for node in gadgets])

        after = {node.name.value: node.is_tall.value for node in await client.all(kind=GADGET_KIND)}
        assert after == {"short": False, "tall": True}
