from __future__ import annotations

import asyncio
import re
from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.constants import InfrahubKind, RelationshipCardinality, RelationshipDirection, RelationshipKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.node.create import create_node
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.core.schema import AttributeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.schema.attribute_parameters import NumberPoolParameters
from infrahub.exceptions import NodeNotFoundError, ValidationError
from infrahub.pools.scope import Division, DivisionElementPath
from tests.adapters.lock.timeline import LockAction
from tests.helpers.agnostic_edges import IsReservedEdge, is_reserved_edge_on
from tests.helpers.constants import LOCK_WAIT_TIMEOUT_SECONDS
from tests.helpers.lock import wait_until_waiting
from tests.helpers.number_pool import (
    SCOPED_ATTRIBUTE_NAME,
    SCOPED_CARD,
    SCOPED_CHASSIS,
    SCOPED_CIRCUIT,
    SCOPED_COMPONENT_POOL_SCHEMA,
    SCOPED_DEVICE,
    SCOPED_POOL_END,
    SCOPED_POOL_SCHEMA,
    SCOPED_POOL_START,
    SCOPED_SITE,
    add_pool_range,
    pool_lock_events,
    provision_schema_number_pools,
    save_schema_kinds,
    scoped_device,
    scoped_device_holding,
    scoped_pool,
    scoped_site,
    stored_scope,
    vlan_id,
)

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from tests.adapters.lock import RecordingLockRegistry
    from tests.adapters.lock.timeline import LockTimeline


def device_payload(name: str, site: Node, pool: CoreNumberPool, role: str | None = "leaf") -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": {"value": name},
        "tags": {"value": ["red"]},
        "site": {"id": site.id},
        "vlan_id": {"from_pool": {"id": pool.id}},
    }
    if role is not None:
        payload["role"] = {"value": role}
    return payload


async def create_in_own_session(db: InfrahubDatabase, branch: Branch, kind: str, payload: dict[str, Any]) -> Node:
    # A session holds a single connection, which cannot serve two racing coroutines.
    async with db.start_session() as session_db:
        return await create_node(
            data=deepcopy(payload),
            db=session_db,
            branch=branch,
            schema=session_db.schema.get(name=kind, branch=branch, duplicate=False),
        )


async def create_device_in_own_session(db: InfrahubDatabase, branch: Branch, payload: dict[str, Any]) -> Node:
    return await create_in_own_session(db=db, branch=branch, kind=SCOPED_DEVICE.kind, payload=payload)


async def save_templated_scoped_schema(db: InfrahubDatabase) -> None:
    """Save the scoped pool test schema with an object template generated for the device."""
    schema = deepcopy(SCOPED_POOL_SCHEMA)
    next(node for node in schema.nodes if node.kind == SCOPED_DEVICE.kind).generate_template = True
    await save_schema_kinds(db=db, schema=schema)
    registry.node[InfrahubKind.NUMBERPOOL] = CoreNumberPool


@pytest.fixture
async def templated_scoped_schema(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    """The scoped pool test schema with an object template generated for the device."""
    await save_templated_scoped_schema(db=db)


@pytest.fixture
async def site_default_filter_schema(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    """The scoped pool test schema with a site that a write can name by its name as a default filter value."""
    schema = deepcopy(SCOPED_POOL_SCHEMA)
    next(node for node in schema.nodes if node.kind == SCOPED_SITE.kind).default_filter = "name__value"
    await save_schema_kinds(db=db, schema=schema)
    registry.node[InfrahubKind.NUMBERPOOL] = CoreNumberPool


async def test_devices_of_two_sites_each_receive_the_first_number(
    db: InfrahubDatabase, default_branch: Branch, site_scoped_pool: CoreNumberPool
) -> None:
    site_a = await scoped_site(db=db, branch=default_branch, name="site-a")
    site_b = await scoped_site(db=db, branch=default_branch, name="site-b")

    device_a1 = await scoped_device(db=db, branch=default_branch, pool=site_scoped_pool, name="device-a1", site=site_a)
    device_b1 = await scoped_device(db=db, branch=default_branch, pool=site_scoped_pool, name="device-b1", site=site_b)
    device_a2 = await scoped_device(db=db, branch=default_branch, pool=site_scoped_pool, name="device-a2", site=site_a)

    assert (vlan_id(device_a1), vlan_id(device_b1), vlan_id(device_a2)) == (1, 1, 2)


@pytest.fixture
async def site_declared_pool(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> CoreNumberPool:
    """The pool the schema creates for a device `vlan_id` that declares the scope `site`."""
    schema = deepcopy(SCOPED_POOL_SCHEMA)
    device = next(node for node in schema.nodes if node.kind == SCOPED_DEVICE.kind)
    device.attributes = [attribute for attribute in device.attributes if attribute.name != SCOPED_ATTRIBUTE_NAME]
    device.attributes.append(
        AttributeSchema(
            name=SCOPED_ATTRIBUTE_NAME,
            kind="NumberPool",
            optional=False,
            read_only=True,
            parameters=NumberPoolParameters(
                start_range=SCOPED_POOL_START, end_range=SCOPED_POOL_END, allocation_scope=["site"]
            ),
        )
    )
    await save_schema_kinds(db=db, schema=schema)
    await provision_schema_number_pools(db=db)
    pools = await NodeManager.query(
        db=db,
        schema=InfrahubKind.NUMBERPOOL,
        filters={"node__value": SCOPED_DEVICE.kind, "node_attribute__value": SCOPED_ATTRIBUTE_NAME},
    )
    assert len(pools) == 1
    pool = pools[0]
    assert isinstance(pool, CoreNumberPool)
    assert pool.get_attribute("allocation_scope").value == stored_scope(names=["site"])
    return pool


async def test_devices_of_two_sites_each_receive_the_first_number_of_a_pool_the_schema_declares(
    db: InfrahubDatabase, default_branch: Branch, site_declared_pool: CoreNumberPool
) -> None:
    site_a = await scoped_site(db=db, branch=default_branch, name="site-a")
    site_b = await scoped_site(db=db, branch=default_branch, name="site-b")

    async def create_device(name: str, site: Node) -> Node:
        device = await Node.init(db=db, schema=SCOPED_DEVICE.kind, branch=default_branch)
        await device.new(db=db, name=name, role="leaf", tags=["red"], site=site)
        await device.save(db=db)
        assert (
            await is_reserved_edge_on(
                db=db, pool_id=site_declared_pool.id, node_id=device.id, attribute_name=SCOPED_ATTRIBUTE_NAME
            )
            == IsReservedEdge.OPEN
        )
        return device

    device_a1 = await create_device(name="device-a1", site=site_a)
    device_b1 = await create_device(name="device-b1", site=site_b)
    device_a2 = await create_device(name="device-a2", site=site_a)

    assert (vlan_id(device_a1), vlan_id(device_b1), vlan_id(device_a2)) == (1, 1, 2)


async def test_a_node_asking_its_scoped_pool_again_gets_its_reserved_number_without_holding_the_pool(
    db: InfrahubDatabase,
    default_branch: Branch,
    site_scoped_pool: CoreNumberPool,
    recording_lock_timeline: LockTimeline,
) -> None:
    """Asking the pool again for a node retrieves the reservation it holds in its division, not a new number."""
    site_a = await scoped_site(db=db, branch=default_branch, name="site-a")
    site_b = await scoped_site(db=db, branch=default_branch, name="site-b")
    await scoped_device(db=db, branch=default_branch, pool=site_scoped_pool, name="device-a1", site=site_a)
    device_b1 = await scoped_device(db=db, branch=default_branch, pool=site_scoped_pool, name="device-b1", site=site_b)
    attribute = device_b1.get_attribute(SCOPED_ATTRIBUTE_NAME)
    division_b = Division(
        elements=(DivisionElementPath(name="scope_device__site", relationship_direction=RelationshipDirection.BIDIR),),
        values=(site_b.id,),
    )

    start = recording_lock_timeline.checkpoint("ask again")

    number = await site_scoped_pool.get_resource(
        db=db,
        branch=default_branch,
        attribute=attribute.schema,
        identifier=device_b1.id,
        attribute_id=attribute.id,
        division=division_b,
    )

    assert attribute.value == 1
    assert number == 1
    assert [
        event.name
        for event in recording_lock_timeline.events
        if event.seq > start and event.name == f"resource_pool.{site_scoped_pool.id}:shared"
    ] == []


async def test_two_writers_in_one_division_receive_two_numbers_under_one_lock(
    db: InfrahubDatabase,
    default_branch: Branch,
    site_scoped_pool: CoreNumberPool,
    recording_lock_timeline: LockTimeline,
) -> None:
    site_a = await scoped_site(db=db, branch=default_branch, name="site-a")
    payloads = [device_payload(name=name, site=site_a, pool=site_scoped_pool) for name in ("device-a1", "device-a2")]
    lock_name = f"resource_pool.{site_scoped_pool.id}.{site_a.id}"
    start = recording_lock_timeline.checkpoint("writes")

    devices = await asyncio.gather(
        *(create_device_in_own_session(db=db, branch=default_branch, payload=payload) for payload in payloads)
    )

    assert sorted(vlan_id(device) for device in devices) == [1, 2]
    assert pool_lock_events(timeline=recording_lock_timeline, pool=site_scoped_pool, after=start) == [
        (lock_name, LockAction.ACQUIRE),
        (lock_name, LockAction.RELEASE),
        (lock_name, LockAction.ACQUIRE),
        (lock_name, LockAction.RELEASE),
    ]


@pytest.mark.neo4j
async def test_two_writers_in_two_divisions_take_different_locks(
    db: InfrahubDatabase,
    default_branch: Branch,
    site_scoped_pool: CoreNumberPool,
    recording_lock_registry: RecordingLockRegistry,
) -> None:
    """The writer of site-b completes while the writer of site-a holds the pool."""
    site_a = await scoped_site(db=db, branch=default_branch, name="site-a")
    site_b = await scoped_site(db=db, branch=default_branch, name="site-b")
    lock_name_a = f"resource_pool.{site_scoped_pool.id}.{site_a.id}"
    lock_name_b = f"resource_pool.{site_scoped_pool.id}.{site_b.id}"
    timeline = recording_lock_registry.timeline
    start = timeline.checkpoint("writes")
    site_a_gate = recording_lock_registry.gate(f"resource_pool.{site_scoped_pool.id}:shared")
    site_a_write = asyncio.create_task(
        create_device_in_own_session(
            db=db, branch=default_branch, payload=device_payload(name="device-a1", site=site_a, pool=site_scoped_pool)
        )
    )
    await site_a_gate.wait_reached()

    site_b_device = await asyncio.wait_for(
        create_device_in_own_session(
            db=db, branch=default_branch, payload=device_payload(name="device-b1", site=site_b, pool=site_scoped_pool)
        ),
        timeout=LOCK_WAIT_TIMEOUT_SECONDS,
    )
    site_a_gate.release()
    site_a_device = await asyncio.wait_for(site_a_write, timeout=LOCK_WAIT_TIMEOUT_SECONDS)

    assert [vlan_id(site_a_device), vlan_id(site_b_device)] == [1, 1]
    assert pool_lock_events(timeline=timeline, pool=site_scoped_pool, after=start) == [
        (lock_name_a, LockAction.ACQUIRE),
        (lock_name_b, LockAction.ACQUIRE),
        (lock_name_b, LockAction.RELEASE),
        (lock_name_a, LockAction.RELEASE),
    ]


@dataclass(frozen=True)
class DirectionalScopeCase:
    name: str
    scope_field: str


DIRECTIONAL_SCOPE_CASES = [
    DirectionalScopeCase(name="outbound", scope_field="a_site"),
    DirectionalScopeCase(name="inbound", scope_field="z_site"),
]


@pytest.mark.parametrize("case", DIRECTIONAL_SCOPE_CASES, ids=[case.name for case in DIRECTIONAL_SCOPE_CASES])
async def test_a_directional_scope_element_divides_by_the_peer_on_its_side(
    db: InfrahubDatabase,
    default_branch: Branch,
    circuit_schema: None,
    recording_lock_timeline: LockTimeline,
    case: DirectionalScopeCase,
) -> None:
    """A circuit links to its other site through the same relationship identifier, in the opposite direction."""
    pool = await scoped_pool(
        db=db, name=f"vlan-per-{case.scope_field}", allocation_scope=[case.scope_field], kind=SCOPED_CIRCUIT.kind
    )
    site_a = await scoped_site(db=db, branch=default_branch, name="site-a")
    site_b = await scoped_site(db=db, branch=default_branch, name="site-b")
    site_c = await scoped_site(db=db, branch=default_branch, name="site-c")

    async def create_circuit(name: str, scoped_end: Node, other_end: Node) -> tuple[int, list[str]]:
        a_site, z_site = (scoped_end, other_end) if case.scope_field == "a_site" else (other_end, scoped_end)
        start = recording_lock_timeline.checkpoint(name)
        circuit = await create_node(
            data={
                "name": {"value": name},
                "a_site": {"id": a_site.id},
                "z_site": {"id": z_site.id},
                "vlan_id": {"from_pool": {"id": pool.id}},
            },
            db=db,
            branch=default_branch,
            schema=db.schema.get(name=SCOPED_CIRCUIT.kind, branch=default_branch, duplicate=False),
        )
        acquired = [
            lock_name
            for lock_name, action in pool_lock_events(timeline=recording_lock_timeline, pool=pool, after=start)
            if action is LockAction.ACQUIRE
        ]
        return vlan_id(circuit), acquired

    first = await create_circuit(name="circuit-1", scoped_end=site_a, other_end=site_b)
    second = await create_circuit(name="circuit-2", scoped_end=site_b, other_end=site_a)
    third = await create_circuit(name="circuit-3", scoped_end=site_a, other_end=site_c)

    assert [first, second, third] == [
        (1, [f"resource_pool.{pool.id}.{site_a.id}"]),
        (1, [f"resource_pool.{pool.id}.{site_b.id}"]),
        (2, [f"resource_pool.{pool.id}.{site_a.id}"]),
    ]


async def test_a_full_division_is_refused_while_another_division_allocates(
    db: InfrahubDatabase, default_branch: Branch, scoped_schema: None
) -> None:
    pool = await CoreNumberPool.init(db=db, schema=InfrahubKind.NUMBERPOOL)
    await pool.new(
        db=db,
        name="vlan-two-per-site",
        node=SCOPED_DEVICE.kind,
        node_attribute=SCOPED_ATTRIBUTE_NAME,
        start_range=1,
        end_range=2,
        allocation_scope=stored_scope(names=["site"]),
    )
    await pool.save(db=db)
    await add_pool_range(db=db, pool=pool, start=1, end=2)
    site_a = await scoped_site(db=db, branch=default_branch, name="site-a")
    site_b = await scoped_site(db=db, branch=default_branch, name="site-b")
    await scoped_device(db=db, branch=default_branch, pool=pool, name="device-a1", site=site_a)
    await scoped_device(db=db, branch=default_branch, pool=pool, name="device-a2", site=site_a)

    with pytest.raises(
        ValidationError,
        match=(
            rf"^Pool vlan-two-per-site \({pool.id}\) has no free number left in its ranges for site '{site_a.id}'\."
            r" at vlan_id\.from_pool$"
        ),
    ):
        await scoped_device(db=db, branch=default_branch, pool=pool, name="device-a3", site=site_a)
    device_b1 = await scoped_device(db=db, branch=default_branch, pool=pool, name="device-b1", site=site_b)

    assert vlan_id(device_b1) == 1
    assert (
        await NodeManager.query(
            db=db, schema=SCOPED_DEVICE.kind, branch=default_branch, filters={"name__value": "device-a3"}
        )
        == []
    )


async def test_an_attribute_element_after_the_pooled_attribute_is_read_before_allocation(
    db: InfrahubDatabase, default_branch: Branch, site_role_scoped_pool: CoreNumberPool
) -> None:
    site_a = await scoped_site(db=db, branch=default_branch, name="site-a")

    leaf = await scoped_device(
        db=db, branch=default_branch, pool=site_role_scoped_pool, name="device-a1", site=site_a, role="leaf"
    )
    spine = await scoped_device(
        db=db, branch=default_branch, pool=site_role_scoped_pool, name="device-a2", site=site_a, role="spine"
    )
    second_leaf = await scoped_device(
        db=db, branch=default_branch, pool=site_role_scoped_pool, name="device-a3", site=site_a, role="leaf"
    )

    assert (vlan_id(leaf), vlan_id(spine), vlan_id(second_leaf)) == (1, 1, 2)


async def test_a_role_set_by_an_object_template_divides_the_lock_and_the_allocation(
    db: InfrahubDatabase, default_branch: Branch, templated_scoped_schema: None, recording_lock_timeline: LockTimeline
) -> None:
    pool = await scoped_pool(db=db, name="vlan-per-site-and-role", allocation_scope=["site", "role"])
    site_a = await scoped_site(db=db, branch=default_branch, name="site-a")
    await scoped_device_holding(
        db=db, branch=default_branch, pool=pool, name="device-a1", site=site_a, number=1, role="from-template"
    )
    template = await Node.init(db=db, schema=f"Template{SCOPED_DEVICE.kind}", branch=default_branch)
    await template.new(db=db, template_name="device-template", role="from-template", tags=["red"])
    await template.save(db=db)
    payload = device_payload(name="device-a2", site=site_a, pool=pool, role=None)
    payload["object_template"] = {"id": template.id}
    expected_lock_name = f"resource_pool.{pool.id}.{site_a.id}.from-template"
    start = recording_lock_timeline.checkpoint("write")

    device = await create_node(
        data=deepcopy(payload),
        db=db,
        branch=default_branch,
        schema=db.schema.get(name=SCOPED_DEVICE.kind, branch=default_branch, duplicate=False),
    )

    assert device.get_attribute("role").value == "from-template"
    assert vlan_id(device) == 2
    assert pool_lock_events(timeline=recording_lock_timeline, pool=pool, after=start) == [
        (expected_lock_name, LockAction.ACQUIRE),
        (expected_lock_name, LockAction.RELEASE),
    ]


async def test_a_role_set_by_a_profile_divides_the_lock_and_the_allocation(
    db: InfrahubDatabase,
    default_branch: Branch,
    site_role_scoped_pool: CoreNumberPool,
    recording_lock_timeline: LockTimeline,
) -> None:
    site_a = await scoped_site(db=db, branch=default_branch, name="site-a")
    await scoped_device_holding(
        db=db,
        branch=default_branch,
        pool=site_role_scoped_pool,
        name="device-a1",
        site=site_a,
        number=1,
        role="from-profile",
    )
    profile = await Node.init(db=db, schema=f"Profile{SCOPED_DEVICE.kind}", branch=default_branch)
    await profile.new(db=db, profile_name="device-profile", profile_priority=1000, role="from-profile")
    await profile.save(db=db)
    payload = device_payload(name="device-a2", site=site_a, pool=site_role_scoped_pool, role=None)
    payload["profiles"] = [{"id": profile.id}]
    expected_lock_name = f"resource_pool.{site_role_scoped_pool.id}.{site_a.id}.from-profile"
    start = recording_lock_timeline.checkpoint("write")

    device = await create_node(
        data=deepcopy(payload),
        db=db,
        branch=default_branch,
        schema=db.schema.get(name=SCOPED_DEVICE.kind, branch=default_branch, duplicate=False),
    )

    stored = await NodeManager.get_one(db=db, branch=default_branch, id=device.id, raise_on_error=True)
    assert stored.get_attribute("role").value == "from-profile"
    assert vlan_id(stored) == 2
    assert pool_lock_events(timeline=recording_lock_timeline, pool=site_role_scoped_pool, after=start) == [
        (expected_lock_name, LockAction.ACQUIRE),
        (expected_lock_name, LockAction.RELEASE),
    ]


async def test_a_provided_number_is_skipped_by_the_next_allocation_in_its_division_only(
    db: InfrahubDatabase, default_branch: Branch, site_scoped_pool: CoreNumberPool
) -> None:
    site_a = await scoped_site(db=db, branch=default_branch, name="site-a")
    site_b = await scoped_site(db=db, branch=default_branch, name="site-b")
    await scoped_device_holding(
        db=db, branch=default_branch, pool=site_scoped_pool, name="device-a1", site=site_a, number=1
    )

    device_a2 = await scoped_device(db=db, branch=default_branch, pool=site_scoped_pool, name="device-a2", site=site_a)
    device_b1 = await scoped_device(db=db, branch=default_branch, pool=site_scoped_pool, name="device-b1", site=site_b)

    assert (vlan_id(device_a2), vlan_id(device_b1)) == (2, 1)


async def test_an_allocation_on_a_branch_whose_schema_lacks_a_scope_element_is_refused(
    db: InfrahubDatabase, default_branch: Branch, scoped_schema: None
) -> None:
    branch = await create_branch(branch_name="predates-the-zone", db=db)
    device_with_zone = deepcopy(SCOPED_DEVICE)
    device_with_zone.attributes.append(AttributeSchema(name="zone", kind="Text", optional=False))
    await save_schema_kinds(db=db, schema=SchemaRoot(nodes=[device_with_zone]))
    pool = await scoped_pool(db=db, name="vlan-per-zone", allocation_scope=["zone"])
    site = await scoped_site(db=db, branch=branch, name="site-a")

    with pytest.raises(
        ValidationError,
        match=re.escape(
            'the scope element "zone" of pool vlan-per-zone does not exist on ScopeDevice on branch'
            " predates-the-zone at vlan_id.from_pool"
        ),
    ):
        await scoped_device(db=db, branch=branch, pool=pool, name="device-1", site=site)

    assert await NodeManager.query(db=db, schema=SCOPED_DEVICE.kind, branch=branch) == []


async def test_an_unscoped_pool_keeps_allocating_from_one_space(
    db: InfrahubDatabase,
    default_branch: Branch,
    unscoped_device_pool: CoreNumberPool,
    recording_lock_timeline: LockTimeline,
) -> None:
    site_a = await scoped_site(db=db, branch=default_branch, name="site-a")
    site_b = await scoped_site(db=db, branch=default_branch, name="site-b")
    lock_name = f"resource_pool.{unscoped_device_pool.id}.all"
    start = recording_lock_timeline.checkpoint("writes")

    devices = [
        await create_device_in_own_session(
            db=db, branch=default_branch, payload=device_payload(name=name, site=site, pool=unscoped_device_pool)
        )
        for name, site in (("device-a1", site_a), ("device-b1", site_b), ("device-a2", site_a))
    ]

    assert [vlan_id(device) for device in devices] == [1, 2, 3]
    assert pool_lock_events(timeline=recording_lock_timeline, pool=unscoped_device_pool, after=start) == 3 * [
        (lock_name, LockAction.ACQUIRE),
        (lock_name, LockAction.RELEASE),
    ]


@pytest.mark.parametrize("allocation_scope", [["site"], None], ids=["scoped", "unscoped"])
async def test_a_site_named_by_an_unknown_name_is_refused_as_without_a_scope(
    db: InfrahubDatabase,
    default_branch: Branch,
    site_default_filter_schema: None,
    allocation_scope: list[str] | None,
) -> None:
    pool = await scoped_pool(db=db, name="vlan", allocation_scope=allocation_scope)
    payload = device_payload(name="device-1", site=await scoped_site(db=db, branch=default_branch, name="a"), pool=pool)
    payload["site"] = {"id": "unknown-site"}

    with pytest.raises(NodeNotFoundError) as exc_info:
        await create_node(
            data=payload,
            db=db,
            branch=default_branch,
            schema=db.schema.get(name=SCOPED_DEVICE.kind, branch=default_branch, duplicate=False),
        )

    assert exc_info.value.node_type == "ScopeSite"
    assert exc_info.value.identifier == "unknown-site"
    assert exc_info.value.message == "Unable to find the node unknown-site / ScopeSite in the database."
    assert await NodeManager.query(db=db, schema=SCOPED_DEVICE.kind, branch=default_branch) == []


async def test_a_site_named_by_its_hfid_allocates_in_its_division(
    db: InfrahubDatabase,
    default_branch: Branch,
    site_scoped_pool: CoreNumberPool,
    recording_lock_timeline: LockTimeline,
) -> None:
    site_a = await scoped_site(db=db, branch=default_branch, name="site-a")
    site_b = await scoped_site(db=db, branch=default_branch, name="site-b")
    await scoped_device(db=db, branch=default_branch, pool=site_scoped_pool, name="device-a1", site=site_a)
    payload = device_payload(name="device-b1", site=site_b, pool=site_scoped_pool)
    payload["site"] = {"hfid": ["site-b"]}
    expected_lock_name = f"resource_pool.{site_scoped_pool.id}.{site_b.id}"
    start = recording_lock_timeline.checkpoint("write")

    device = await create_device_in_own_session(db=db, branch=default_branch, payload=payload)

    assert vlan_id(device) == 1
    assert pool_lock_events(timeline=recording_lock_timeline, pool=site_scoped_pool, after=start) == [
        (expected_lock_name, LockAction.ACQUIRE),
        (expected_lock_name, LockAction.RELEASE),
    ]


@dataclass
class TemplatePoolDataset:
    """Three pools over the device's `vlan_id` that a device template each names, and the numbers they hold.

    The pool scoped by `site`: site-a holds 1. The unscoped pool: 1 is held. The pool scoped by `role`: the leaves
    hold 1 and the spines hold 1 to 3. Each template sets the role leaf.
    """

    default_branch: Branch
    pools: dict[str, CoreNumberPool]
    sites: dict[str, Node]
    templates: dict[str, Node]


@dataclass
class TemplatePoolCase:
    name: str
    pool: str
    site: str
    expected_number: int
    expected_division: str | None


TEMPLATE_POOL_CASES = [
    # The device sits in site-b, so the number site-a holds does not count.
    TemplatePoolCase(name="scoped-by-site", pool="site", site="site-b", expected_number=1, expected_division="site-b"),
    TemplatePoolCase(name="unscoped", pool="unscoped", site="site-b", expected_number=2, expected_division=None),
    # Only the template sets the role, and the spines hold 1 to 3, so 2 comes only from the leaf division.
    TemplatePoolCase(name="scoped-by-role", pool="role", site="site-a", expected_number=2, expected_division="leaf"),
]


class TestObjectTemplateNamingAPool:
    """Every test writes one device through a pool that no other test of the class writes through."""

    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> TemplatePoolDataset:
        branch = default_branch_scope_class
        await save_templated_scoped_schema(db=db)
        pools = {
            "site": await scoped_pool(db=db, name="vlan-per-site", allocation_scope=["site"]),
            "unscoped": await scoped_pool(db=db, name="vlan", allocation_scope=None),
            "role": await scoped_pool(db=db, name="vlan-per-role", allocation_scope=["role"]),
        }
        sites = {name: await scoped_site(db=db, branch=branch, name=name) for name in ("site-a", "site-b")}
        for pool_name in ("site", "unscoped"):
            await scoped_device_holding(
                db=db,
                branch=branch,
                pool=pools[pool_name],
                name=f"{pool_name}-holder-1",
                site=sites["site-a"],
                number=1,
            )
        for role, numbers in (("leaf", [1]), ("spine", [1, 2, 3])):
            for number in numbers:
                await scoped_device_holding(
                    db=db,
                    branch=branch,
                    pool=pools["role"],
                    name=f"{role}-holder-{number}",
                    site=sites["site-a"],
                    number=number,
                    role=role,
                )
        templates = {}
        for pool_name, pool in pools.items():
            template = await Node.init(db=db, schema=f"Template{SCOPED_DEVICE.kind}", branch=branch)
            await template.new(
                db=db,
                template_name=f"template-of-{pool_name}",
                role="leaf",
                tags=["red"],
                vlan_id_from_resource_pool={"id": pool.id},
            )
            await template.save(db=db)
            templates[pool_name] = template
        return TemplatePoolDataset(default_branch=branch, pools=pools, sites=sites, templates=templates)

    @pytest.mark.parametrize("case", TEMPLATE_POOL_CASES, ids=[case.name for case in TEMPLATE_POOL_CASES])
    async def test_the_device_allocates_in_its_division_of_the_pool_its_template_names(
        self,
        db: InfrahubDatabase,
        dataset: TemplatePoolDataset,
        recording_lock_timeline: LockTimeline,
        case: TemplatePoolCase,
    ) -> None:
        branch = dataset.default_branch
        pool = dataset.pools[case.pool]
        payload = {
            "name": {"value": f"device-of-{case.name}"},
            "site": {"id": dataset.sites[case.site].id},
            "object_template": {"id": dataset.templates[case.pool].id},
        }
        division_key = (
            dataset.sites[case.expected_division].id
            if case.expected_division in dataset.sites
            else case.expected_division
        )
        expected_lock_name = f"resource_pool.{pool.id}.{division_key or 'all'}"
        start = recording_lock_timeline.checkpoint("write")

        device = await create_device_in_own_session(db=db, branch=branch, payload=payload)

        stored = await NodeManager.get_one(db=db, branch=branch, id=device.id, raise_on_error=True)
        assert stored.get_attribute("role").value == "leaf"
        assert vlan_id(stored) == case.expected_number
        assert pool_lock_events(timeline=recording_lock_timeline, pool=pool, after=start) == [
            (expected_lock_name, LockAction.ACQUIRE),
            (expected_lock_name, LockAction.RELEASE),
        ]


async def save_sited_component_pool_schema(db: InfrahubDatabase) -> None:
    """Save a chassis whose cards are components created from subtemplates, each card in a site."""
    schema = deepcopy(SCOPED_COMPONENT_POOL_SCHEMA)
    card = next(node for node in schema.nodes if node.kind == SCOPED_CARD.kind)
    card.relationships.append(
        RelationshipSchema(
            name="site",
            peer=SCOPED_SITE.kind,
            identifier="scope_card__site",
            kind=RelationshipKind.ATTRIBUTE,
            cardinality=RelationshipCardinality.ONE,
            optional=False,
        )
    )
    schema.nodes.append(deepcopy(SCOPED_SITE))
    await save_schema_kinds(db=db, schema=schema)
    registry.node[InfrahubKind.NUMBERPOOL] = CoreNumberPool


async def card_holding(
    db: InfrahubDatabase,
    branch: Branch,
    pool: CoreNumberPool,
    chassis: Node,
    site: Node,
    number: int,
    slot_group: str | None = None,
) -> Node:
    """A card holding a `vlan_id` it provided, which the pool tracks without allocating it."""
    card = await Node.init(db=db, schema=SCOPED_CARD.kind, branch=branch)
    await card.new(
        db=db,
        name=f"card-{pool.get_attribute('name').value}-{site.get_attribute('name').value}-{slot_group}-{number}",
        chassis=chassis,
        site=site,
        slot_group=slot_group,
        vlan_id={"value": number, "from_pool": {"id": pool.id}},
    )
    await card.save(db=db)
    return card


@dataclass
class ComponentPoolDataset:
    """Three pools over the card's `vlan_id` that a card subtemplate each names, and the numbers they hold.

    The pool scoped by `chassis`: chassis-a holds 1. The pool scoped by `slot_group`: x holds 1 and y holds 1 to 3.
    The pool scoped by `site`: site-a holds 1 and site-b holds 1 to 3. Each chassis template has one card subtemplate:
    the one for `chassis` sets site-a, the one for `slot_group` sets site-a and the profile that sets the slot group
    x, and the one for `site` sets only the profile that sets site-a.
    """

    default_branch: Branch
    pools: dict[str, CoreNumberPool]
    sites: dict[str, Node]
    templates: dict[str, Node]


@dataclass
class ComponentPoolCase:
    name: str
    pool: str
    expected_number: int
    expected_division: str
    """A site name, `new-chassis` for the chassis the test creates, or the division key itself."""


COMPONENT_POOL_CASES = [
    # Chassis-a holds 1, so 1 comes only from the new chassis' own division.
    ComponentPoolCase(name="scoped-by-chassis", pool="chassis", expected_number=1, expected_division="new-chassis"),
    # Y holds 1 to 3, so 2 comes only from the slot group the profile on the subtemplate sets.
    ComponentPoolCase(name="slot-group-set-by-a-profile", pool="slot_group", expected_number=2, expected_division="x"),
    # Site-b holds 1 to 3, so 2 comes only from the site the profile on the subtemplate sets.
    ComponentPoolCase(name="site-set-by-a-profile", pool="site", expected_number=2, expected_division="site-a"),
]


class TestSubtemplateNamingAPool:
    """Every test creates one chassis whose card draws through a pool that no other test of the class draws through."""

    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> ComponentPoolDataset:
        branch = default_branch_scope_class
        await save_sited_component_pool_schema(db=db)
        pools = {
            scope: await scoped_pool(db=db, name=f"vlan-per-{scope}", allocation_scope=[scope], kind=SCOPED_CARD.kind)
            for scope in ("chassis", "slot_group", "site")
        }
        sites = {name: await scoped_site(db=db, branch=branch, name=name) for name in ("site-a", "site-b")}
        chassis_a = await Node.init(db=db, schema=SCOPED_CHASSIS.kind, branch=branch)
        await chassis_a.new(db=db, name="chassis-a")
        await chassis_a.save(db=db)
        await card_holding(
            db=db, branch=branch, pool=pools["chassis"], chassis=chassis_a, site=sites["site-a"], number=1
        )
        for slot_group, numbers in (("x", [1]), ("y", [1, 2, 3])):
            for number in numbers:
                await card_holding(
                    db=db,
                    branch=branch,
                    pool=pools["slot_group"],
                    chassis=chassis_a,
                    site=sites["site-a"],
                    number=number,
                    slot_group=slot_group,
                )
        for site_name, numbers in (("site-a", [1]), ("site-b", [1, 2, 3])):
            for number in numbers:
                await card_holding(
                    db=db, branch=branch, pool=pools["site"], chassis=chassis_a, site=sites[site_name], number=number
                )
        slot_group_profile = await Node.init(db=db, schema=f"Profile{SCOPED_CARD.kind}", branch=branch)
        await slot_group_profile.new(db=db, profile_name="slot-group-x", profile_priority=1000, slot_group="x")
        await slot_group_profile.save(db=db)
        site_profile = await Node.init(db=db, schema=f"Profile{SCOPED_CARD.kind}", branch=branch)
        await site_profile.new(db=db, profile_name="site-a-cards", profile_priority=1000, site=sites["site-a"])
        await site_profile.save(db=db)
        subtemplate_fields: dict[str, dict[str, Any]] = {
            "chassis": {"site": sites["site-a"]},
            "slot_group": {"site": sites["site-a"], "profiles": [slot_group_profile]},
            "site": {"profiles": [site_profile]},
        }
        templates = {}
        subtemplates = {}
        for scope, fields in subtemplate_fields.items():
            template = await Node.init(db=db, schema=f"Template{SCOPED_CHASSIS.kind}", branch=branch)
            await template.new(db=db, template_name=f"chassis-template-of-{scope}")
            await template.save(db=db)
            subtemplate = await Node.init(db=db, schema=f"Template{SCOPED_CARD.kind}", branch=branch)
            await subtemplate.new(
                db=db,
                template_name=f"card-template-of-{scope}",
                name="card-1",
                chassis=template.id,
                vlan_id_from_resource_pool={"id": pools[scope].id},
                **fields,
            )
            await subtemplate.save(db=db)
            templates[scope] = template
            subtemplates[scope] = subtemplate
        # The profile does not write its slot group onto the subtemplate, so the card takes it from the profile.
        stored_subtemplate = await NodeManager.get_one(
            db=db, branch=branch, id=subtemplates["slot_group"].id, raise_on_error=True
        )
        assert stored_subtemplate.get_attribute("slot_group").value is None
        return ComponentPoolDataset(default_branch=branch, pools=pools, sites=sites, templates=templates)

    @pytest.mark.parametrize("case", COMPONENT_POOL_CASES, ids=[case.name for case in COMPONENT_POOL_CASES])
    async def test_the_component_allocates_in_its_division_of_the_pool_its_subtemplate_names(
        self,
        db: InfrahubDatabase,
        dataset: ComponentPoolDataset,
        recording_lock_timeline: LockTimeline,
        case: ComponentPoolCase,
    ) -> None:
        branch = dataset.default_branch
        pool = dataset.pools[case.pool]
        start = recording_lock_timeline.checkpoint("write")

        chassis = await create_node(
            data={
                "name": {"value": f"chassis-of-{case.name}"},
                "object_template": {"id": dataset.templates[case.pool].id},
            },
            db=db,
            branch=branch,
            schema=db.schema.get(name=SCOPED_CHASSIS.kind, branch=branch, duplicate=False),
        )

        cards = await NodeManager.query(
            db=db, schema=SCOPED_CARD.kind, branch=branch, filters={"chassis__ids": [chassis.id]}
        )
        card_sites = [await card.get_relationship("site").get_peer(db=db) for card in cards]
        assert [(site.id if site else None, vlan_id(card)) for site, card in zip(card_sites, cards, strict=True)] == [
            (dataset.sites["site-a"].id, case.expected_number)
        ]
        division_key = {"new-chassis": chassis.id, **{name: site.id for name, site in dataset.sites.items()}}.get(
            case.expected_division, case.expected_division
        )
        expected_lock_name = f"resource_pool.{pool.id}.{division_key}"
        assert pool_lock_events(timeline=recording_lock_timeline, pool=pool, after=start) == [
            (expected_lock_name, LockAction.ACQUIRE),
            (expected_lock_name, LockAction.RELEASE),
        ]


async def test_a_template_create_and_a_create_in_the_division_of_its_second_component_both_complete(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    recording_lock_registry: RecordingLockRegistry,
) -> None:
    """A card created in site-b holds the site's lock while the chassis template reaches its card of site-b."""
    await save_sited_component_pool_schema(db=db)
    pool = await scoped_pool(db=db, name="vlan-per-site", allocation_scope=["site"], kind=SCOPED_CARD.kind)
    site_a = await scoped_site(db=db, branch=default_branch, name="site-a")
    site_b = await scoped_site(db=db, branch=default_branch, name="site-b")
    chassis_a = await Node.init(db=db, schema=SCOPED_CHASSIS.kind, branch=default_branch)
    await chassis_a.new(db=db, name="chassis-a")
    await chassis_a.save(db=db)
    template = await Node.init(db=db, schema=f"Template{SCOPED_CHASSIS.kind}", branch=default_branch)
    await template.new(db=db, template_name="chassis-template")
    await template.save(db=db)
    for site in (site_a, site_b):
        subtemplate = await Node.init(db=db, schema=f"Template{SCOPED_CARD.kind}", branch=default_branch)
        await subtemplate.new(
            db=db,
            template_name=f"card-template-{site.get_attribute('name').value}",
            name=f"card-{site.get_attribute('name').value}",
            chassis=template.id,
            site=site,
            vlan_id_from_resource_pool={"id": pool.id},
        )
        await subtemplate.save(db=db)
    site_b_lock_name = f"resource_pool.{pool.id}.{site_b.id}"
    card_gate = recording_lock_registry.gate(f"resource_pool.{pool.id}:shared")
    card_write = asyncio.create_task(
        create_in_own_session(
            db=db,
            branch=default_branch,
            kind=SCOPED_CARD.kind,
            payload={
                "name": {"value": "card-b1"},
                "chassis": {"id": chassis_a.id},
                "site": {"id": site_b.id},
                "vlan_id": {"from_pool": {"id": pool.id}},
            },
        )
    )
    await card_gate.wait_reached()
    chassis_write = asyncio.create_task(
        create_in_own_session(
            db=db,
            branch=default_branch,
            kind=SCOPED_CHASSIS.kind,
            payload={"name": {"value": "chassis-b"}, "object_template": {"id": template.id}},
        )
    )
    await wait_until_waiting(timeline=recording_lock_registry.timeline, name=site_b_lock_name)

    card_gate.release()
    _, blocked = await asyncio.wait([card_write, chassis_write], timeout=LOCK_WAIT_TIMEOUT_SECONDS)
    for write in blocked:
        write.cancel()
    await asyncio.gather(*blocked, return_exceptions=True)

    assert len(blocked) == 0
    chassis = chassis_write.result()
    cards = await NodeManager.query(
        db=db, schema=SCOPED_CARD.kind, branch=default_branch, filters={"chassis__ids": [chassis.id]}
    )
    card_sites = [await card.get_relationship("site").get_peer(db=db) for card in cards]
    assert sorted((site.id, vlan_id(card)) for site, card in zip(card_sites, cards, strict=True)) == sorted(
        [(site_a.id, 1), (site_b.id, 2)]
    )
    assert vlan_id(card_write.result()) == 1
