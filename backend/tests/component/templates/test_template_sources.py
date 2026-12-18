from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import SYSTEM_USER_ID, InfrahubKind
from infrahub.core.manager import NodeManager
from infrahub.core.node.create import create_node
from infrahub.core.ownership.models import (
    NODE_SOURCES_HOLDER,
    NODE_TARGET_SOURCES_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
    StoredOwnerState,
)
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.ownership.writer import OwnerStatesWrite
from infrahub.core.registry import registry
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from tests.constants import TestKind
from tests.helpers.graphql import graphql_query
from tests.helpers.ownership import add_node, set_owners
from tests.helpers.schema import DEVICE_SCHEMA, load_schema

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.database import InfrahubDatabase

DEVICE_TEMPLATE = f"Template{TestKind.DEVICE}"
INTERFACE_TEMPLATE = f"Template{TestKind.PHYSICAL_INTERFACE}"
DEVICE_PROFILE = f"Profile{TestKind.DEVICE}"

UPDATE_DEVICE_TEMPLATE = f"""
mutation($id: String!, $metadata: NodeMetadataInput) {{
    {DEVICE_TEMPLATE}Update(data: {{id: $id, node_metadata: $metadata}}) {{ ok }}
}}
"""


@dataclass
class SourcesDataset:
    branch: Branch
    groups: dict[str, str]
    """The ID of each account group, by name."""


@pytest.fixture
async def dataset(db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: None) -> SourcesDataset:
    await load_schema(db=db, schema=DEVICE_SCHEMA, branch_name=default_branch.name)
    groups = {
        name: (await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name=name)).id
        for name in ("dc-emea", "dc-security", "network-emea")
    }
    return SourcesDataset(branch=default_branch, groups=groups)


def _attribute_sources(name: str) -> HolderKey:
    return HolderKey(vertex=HolderVertex.ATTRIBUTE, holds=HolderList.SOURCES, attribute=name)


async def _give(db: InfrahubDatabase, dataset: SourcesDataset, node_id: str, **fields: tuple[str, ...]) -> None:
    """Make a template or a profile give the sources of these account groups, to the node for the `node` key."""
    for field_name, names in fields.items():
        holder = NODE_TARGET_SOURCES_HOLDER
        if field_name != "node":
            holder = HolderKey(vertex=HolderVertex.TARGET_SET, holds=HolderList.SOURCES, attribute=field_name)
        await set_owners(
            db=db,
            branch=dataset.branch,
            node_id=node_id,
            holder=holder,
            owner_ids=tuple(dataset.groups[name] for name in names),
        )


async def _sources(
    db: InfrahubDatabase, dataset: SourcesDataset, node_id: str, *attributes: str
) -> dict[str, set[str]]:
    """Return the sources that the node and these attributes store, with `node` as the key of the node."""
    stored = (
        await OwnershipRepository(db=db, branch=dataset.branch, at=None).read(node_ids=[node_id], attributes=True)
    )[node_id]
    holders = {"node": NODE_SOURCES_HOLDER} | {name: _attribute_sources(name) for name in attributes}
    return {name: set(stored.get(holder).owner_ids or ()) for name, holder in holders.items()}


async def _device_template(db: InfrahubDatabase, name: str, **fields: Any) -> Node:
    return await add_node(
        db=db, kind=DEVICE_TEMPLATE, template_name=name, manufacturer="Acme", weight=1, airflow="Passive", **fields
    )


async def _create(
    db: InfrahubDatabase,
    dataset: SourcesDataset,
    kind: str,
    data: dict[str, Any],
    owner_write: OwnerStatesWrite | None = None,
) -> Node:
    return await create_node(
        data=data,
        db=db,
        branch=dataset.branch,
        schema=registry.schema.get(name=kind, branch=dataset.branch),
        owner_write=owner_write,
    )


async def test_template_gives_its_sources_to_the_node_and_to_its_components(
    db: InfrahubDatabase, dataset: SourcesDataset
) -> None:
    groups = dataset.groups
    template = await _device_template(db=db, name="emea-leaf")
    await _give(db, dataset, template.id, node=("dc-emea",), manufacturer=("dc-security",))
    subtemplate = await add_node(
        db=db,
        kind=INTERFACE_TEMPLATE,
        template_name="emea-leaf-eth0",
        name="eth0",
        phys_type="SFP+ (10GE)",
        device=template.id,
    )
    await _give(db, dataset, subtemplate.id, node=("network-emea",), phys_type=("dc-security",))

    device = await _create(db, dataset, TestKind.DEVICE, {"name": "leaf-1", "object_template": {"id": template.id}})

    interfaces = await NodeManager.query(db=db, schema=TestKind.PHYSICAL_INTERFACE, branch=dataset.branch)
    assert await _sources(db, dataset, device.id, "manufacturer", "weight") == {
        "node": {groups["dc-emea"], template.id},
        "manufacturer": {groups["dc-security"], template.id},
        "weight": {template.id},
    }
    assert await _sources(db, dataset, interfaces[0].id, "phys_type", "name") == {
        "node": {groups["network-emea"], subtemplate.id},
        "phys_type": {groups["dc-security"], subtemplate.id},
        "name": {subtemplate.id},
    }

    # A later change of the template does not reach the device.
    await _give(db, dataset, template.id, node=("network-emea",))
    assert (await _sources(db, dataset, device.id))["node"] == {groups["dc-emea"], template.id}


@pytest.mark.parametrize(
    "node_sources", [pytest.param(("network-emea",), id="own_list"), pytest.param((), id="no_source")]
)
async def test_create_keeps_the_sources_that_it_sets(
    db: InfrahubDatabase, dataset: SourcesDataset, node_sources: tuple[str, ...]
) -> None:
    template = await _device_template(db=db, name="kept-leaf")
    await _give(db, dataset, template.id, node=("dc-emea",), manufacturer=("dc-security",))
    # An empty list of sources reaches the create as a state with no source.
    source_ids = tuple(dataset.groups[name] for name in node_sources) or None

    device = await _create(
        db,
        dataset,
        TestKind.DEVICE,
        {"name": "leaf-2", "manufacturer": {"value": "mine"}, "object_template": {"id": template.id}},
        owner_write=OwnerStatesWrite(
            owner_states={NODE_SOURCES_HOLDER: StoredOwnerState(owner_ids=source_ids)}, user_id=SYSTEM_USER_ID
        ),
    )

    assert await _sources(db, dataset, device.id, "manufacturer") == {
        "node": set(source_ids or ()),
        "manufacturer": set(),
    }


@pytest.mark.parametrize(
    "profile_sources",
    [pytest.param(("network-emea",), id="profile_gives_sources"), pytest.param((), id="profile_gives_no_source")],
)
async def test_profile_of_the_template_gives_the_list_of_the_value(
    db: InfrahubDatabase, dataset: SourcesDataset, profile_sources: tuple[str, ...]
) -> None:
    profile = await add_node(db=db, kind=DEVICE_PROFILE, profile_name="profile-of-template", part_number="from-profile")
    await _give(db, dataset, profile.id, part_number=profile_sources)
    template = await _create(
        db,
        dataset,
        DEVICE_TEMPLATE,
        {
            "template_name": "profiled-leaf",
            "manufacturer": "Acme",
            "weight": 1,
            "airflow": "Passive",
            "profiles": [{"id": profile.id}],
        },
    )
    await _give(db, dataset, template.id, part_number=("dc-security",))

    device = await _create(db, dataset, TestKind.DEVICE, {"name": "leaf-3", "object_template": {"id": template.id}})

    assert device.part_number.value == "from-profile"
    assert (await _sources(db, dataset, device.id, "part_number"))["part_number"] == {
        *(dataset.groups[name] for name in profile_sources),
        profile.id,
    }


async def test_profile_of_the_node_keeps_the_sources_of_a_value_that_the_template_copied(
    db: InfrahubDatabase, dataset: SourcesDataset
) -> None:
    profile = await add_node(db=db, kind=DEVICE_PROFILE, profile_name="profile-of-device", manufacturer="Other")
    await _give(db, dataset, profile.id, manufacturer=("network-emea",))
    template = await _device_template(db=db, name="copied-leaf")
    await _give(db, dataset, template.id, manufacturer=("dc-security",))

    device = await _create(
        db,
        dataset,
        TestKind.DEVICE,
        {"name": "leaf-4", "object_template": {"id": template.id}, "profiles": [{"id": profile.id}]},
    )

    assert device.manufacturer.value == "Acme"
    assert (await _sources(db, dataset, device.id, "manufacturer"))["manufacturer"] == {
        dataset.groups["dc-security"],
        template.id,
    }


async def test_component_keeps_the_list_of_its_profile(db: InfrahubDatabase, dataset: SourcesDataset) -> None:
    profile = await add_node(
        db=db, kind=f"Profile{TestKind.PHYSICAL_INTERFACE}", profile_name="disabled", enabled=False
    )
    await _give(db, dataset, profile.id, enabled=("network-emea",))
    template = await _device_template(db=db, name="disabled-leaf")
    await _create(
        db,
        dataset,
        INTERFACE_TEMPLATE,
        {
            "template_name": "disabled-leaf-eth0",
            "name": "eth0",
            "phys_type": "SFP+ (10GE)",
            "device": {"id": template.id},
            "profiles": [{"id": profile.id}],
        },
    )

    await _create(db, dataset, TestKind.DEVICE, {"name": "leaf-5", "object_template": {"id": template.id}})

    interfaces = await NodeManager.query(db=db, schema=TestKind.PHYSICAL_INTERFACE, branch=dataset.branch)
    assert interfaces[0].enabled.value is False
    assert (await _sources(db, dataset, interfaces[0].id, "enabled"))["enabled"] == {
        dataset.groups["network-emea"],
        profile.id,
    }


async def test_template_refuses_sources_for_a_relationship_that_it_does_not_copy(
    db: InfrahubDatabase, dataset: SourcesDataset
) -> None:
    template = await _device_template(db=db, name="component-sources-leaf")

    result = await graphql_query(
        query=UPDATE_DEVICE_TEMPLATE,
        db=db,
        branch=dataset.branch,
        variables={
            "id": template.id,
            "metadata": {
                "target_field_sources": [{"field": "interfaces", "sources": [{"id": dataset.groups["dc-emea"]}]}]
            },
        },
        service=await InfrahubServices.new(workflow=WorkflowLocalExecution()),
    )

    assert result.errors
    assert result.errors[0].message == (
        f"interfaces is not an attribute or a relationship that {DEVICE_TEMPLATE} sets"
        " at node_metadata.target_field_sources"
    )
