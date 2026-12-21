from __future__ import annotations

from copy import deepcopy
from operator import itemgetter
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from tests.helpers.schema.lag_interface import LAG_SCHEMA

from ..shared import load_schema
from .shared import TestSchemaLifecycleBase

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient
    from infrahub_sdk.schema import MainSchemaTypesAPI

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

LAG_BRANCH = "lag-sections"
RELABEL_BRANCH = "lag-sections-relabel"
L2_KIND = "InfraLagInterfaceL2"
L3_KIND = "InfraLagInterfaceL3"

L2_SECTIONS = [
    {
        "name": "details",
        "label": "Details",
        "description": None,
        "order_weight": 1,
        "collapsible": False,
        "collapsed": False,
        "state": "present",
        "inherited": False,
        "builtin": True,
    },
    {
        "name": "lacp",
        "label": "LACP",
        "description": None,
        "order_weight": 100,
        "collapsible": True,
        "collapsed": False,
        "state": "present",
        "inherited": True,
        "builtin": False,
    },
    {
        "name": "layer2",
        "label": "Layer 2",
        "description": "Switching settings of the bundle",
        "order_weight": 200,
        "collapsible": True,
        "collapsed": False,
        "state": "present",
        "inherited": True,
        "builtin": False,
    },
    {
        "name": "layer3",
        "label": "Layer 3",
        "description": None,
        "order_weight": 300,
        "collapsible": True,
        "collapsed": True,
        "state": "present",
        "inherited": True,
        "builtin": False,
    },
]


def _sections(node: MainSchemaTypesAPI) -> list[dict[str, Any]]:
    return sorted((section.model_dump() for section in node.sections), key=itemgetter("order_weight"))


def _field_sections(node: MainSchemaTypesAPI) -> dict[str, str]:
    return {field.name: field.section for field in [*node.attributes, *node.relationships]}


class TestSchemaLifecycleSectionsBranchMerge(TestSchemaLifecycleBase):
    @pytest.fixture(scope="class")
    def schema_lag(self) -> dict[str, Any]:
        return deepcopy(LAG_SCHEMA)

    @pytest.fixture(scope="class")
    async def initial_schema(
        self, db: InfrahubDatabase, initialize_registry: None, schema_step01: dict[str, Any]
    ) -> None:
        """Persist a first schema on the default branch, as a running instance has before any branch exists."""
        await load_schema(db=db, schema=schema_step01)

    @pytest.fixture(scope="class")
    def schema_lag_relabelled(self, schema_lag: dict[str, Any]) -> dict[str, Any]:
        schema = deepcopy(schema_lag)
        lacp = next(section for section in schema["generics"][0]["sections"] if section["name"] == "lacp")
        lacp["label"] = "Link aggregation"
        return schema

    async def test_sections_loaded_on_a_branch_are_returned_on_that_branch(
        self,
        client: InfrahubClient,
        default_branch: Branch,
        initial_schema: None,
        schema_lag: dict[str, Any],
    ) -> None:
        await client.branch.create(branch_name=LAG_BRANCH, sync_with_git=False)
        response = await client.schema.load(schemas=[schema_lag], branch=LAG_BRANCH)
        assert not response.errors

        l2 = await client.schema.get(kind=L2_KIND, branch=LAG_BRANCH, refresh=True)
        assert _sections(l2) == L2_SECTIONS
        assert _field_sections(l2) == {
            "name": "details",
            "description": "details",
            "lacp_rate": "lacp",
            "lacp_mode": "lacp",
            "l2_mode": "layer2",
            "mac_address": "layer2",
            "mtu": "layer3",
            "sub_interfaces": "layer2",
            "member_of_groups": "details",
            "subscriber_of_groups": "details",
            "profiles": "details",
        }

        l3 = await client.schema.get(kind=L3_KIND, branch=LAG_BRANCH)
        assert [(section["label"], section["inherited"]) for section in _sections(l3)] == [
            ("Details", False),
            ("LACP", True),
            ("Layer 2", True),
            ("Layer 3 (routed)", False),
        ]

        default_schema = await client.schema.all(branch=default_branch.name, refresh=True)
        assert L2_KIND not in default_schema

    async def test_merging_the_branch_returns_the_sections_on_the_default_branch(
        self, db: InfrahubDatabase, client: InfrahubClient, default_branch: Branch
    ) -> None:
        await client.branch.merge(branch_name=LAG_BRANCH)

        l2 = await client.schema.get(kind=L2_KIND, branch=default_branch.name, refresh=True)
        assert _sections(l2) == L2_SECTIONS
        assert _field_sections(l2)["mtu"] == "layer3"
        assert _field_sections(l2)["sub_interfaces"] == "layer2"

        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
        stored_l2 = stored_schema.get_node(name=L2_KIND, duplicate=False)
        assert [section.name for section in stored_l2.sections] == ["details", "lacp", "layer2", "layer3"]
        assert stored_l2.get_attribute(name="mtu").section == "layer3"
        assert stored_l2.get_relationship(name="sub_interfaces").section == "layer2"

    async def test_a_label_change_on_the_branch_is_returned_only_on_that_branch(
        self, client: InfrahubClient, default_branch: Branch, schema_lag_relabelled: dict[str, Any]
    ) -> None:
        await client.branch.create(branch_name=RELABEL_BRANCH, sync_with_git=False)

        response = await client.schema.load(schemas=[schema_lag_relabelled], branch=RELABEL_BRANCH)
        assert not response.errors
        assert response.schema_updated

        l2 = await client.schema.get(kind=L2_KIND, branch=RELABEL_BRANCH, refresh=True)
        assert [section["label"] for section in _sections(l2)] == ["Details", "Link aggregation", "Layer 2", "Layer 3"]

        default_l2 = await client.schema.get(kind=L2_KIND, branch=default_branch.name, refresh=True)
        assert [section["label"] for section in _sections(default_l2)] == ["Details", "LACP", "Layer 2", "Layer 3"]
