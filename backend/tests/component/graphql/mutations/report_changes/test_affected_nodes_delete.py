from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import (
    InfrahubKind,
    RelationshipCardinality,
    RelationshipDeleteBehavior,
    RelationshipKind,
)
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from tests.helpers.affected_nodes import expected_entries_from_events, response_entries, run_mutation_and_capture
from tests.helpers.schema import load_schema

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

OWNER_KIND = "TestingOwner"
VEHICLE_KIND = "TestingVehicle"
PET_KIND = "TestingPet"
RESIDENCE_KIND = "TestingResidence"
BADGE_KIND = "TestingBadge"
DEPOT_KIND = "TestingDepot"

OWNER = NodeSchema(
    name="Owner",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    relationships=[
        RelationshipSchema(
            name="vehicles",
            peer=VEHICLE_KIND,
            identifier="owner__vehicle",
            cardinality=RelationshipCardinality.MANY,
            optional=True,
            on_delete=RelationshipDeleteBehavior.CASCADE,
        ),
        RelationshipSchema(
            name="pets",
            peer=PET_KIND,
            identifier="owner__pet",
            cardinality=RelationshipCardinality.MANY,
            optional=True,
            on_delete=RelationshipDeleteBehavior.CASCADE,
        ),
        RelationshipSchema(
            name="home",
            peer=RESIDENCE_KIND,
            identifier="owner__home",
            kind=RelationshipKind.ATTRIBUTE,
            cardinality=RelationshipCardinality.ONE,
            optional=True,
        ),
        RelationshipSchema(
            name="badge",
            peer=BADGE_KIND,
            identifier="owner__badge",
            kind=RelationshipKind.ATTRIBUTE,
            cardinality=RelationshipCardinality.ONE,
            optional=True,
        ),
    ],
)

VEHICLE = NodeSchema(
    name="Vehicle",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    relationships=[
        RelationshipSchema(
            name="owner",
            peer=OWNER_KIND,
            identifier="owner__vehicle",
            kind=RelationshipKind.ATTRIBUTE,
            cardinality=RelationshipCardinality.ONE,
            optional=True,
        ),
        RelationshipSchema(
            name="garage",
            peer=RESIDENCE_KIND,
            identifier="vehicle__garage",
            kind=RelationshipKind.ATTRIBUTE,
            cardinality=RelationshipCardinality.ONE,
            optional=True,
        ),
    ],
)

PET = NodeSchema(
    name="Pet",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    attributes=[AttributeSchema(name="name", kind="Text")],
    relationships=[
        RelationshipSchema(
            name="owner",
            peer=OWNER_KIND,
            identifier="owner__pet",
            kind=RelationshipKind.ATTRIBUTE,
            cardinality=RelationshipCardinality.ONE,
            optional=True,
        ),
    ],
)

RESIDENCE = NodeSchema(
    name="Residence",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    relationships=[
        RelationshipSchema(
            name="residents",
            peer=OWNER_KIND,
            identifier="owner__home",
            cardinality=RelationshipCardinality.MANY,
            optional=True,
        ),
        RelationshipSchema(
            name="parked_vehicles",
            peer=VEHICLE_KIND,
            identifier="vehicle__garage",
            cardinality=RelationshipCardinality.MANY,
            optional=True,
        ),
    ],
)

BADGE = NodeSchema(
    name="Badge",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
)

DEPOT = NodeSchema(
    name="Depot",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    relationships=[
        RelationshipSchema(
            name="fleets",
            peer=InfrahubKind.STANDARDGROUP,
            identifier="depot__fleets",
            cardinality=RelationshipCardinality.MANY,
            optional=True,
            on_delete=RelationshipDeleteBehavior.CASCADE,
        ),
    ],
)

REPORT_FIELDS = "ok affected_nodes { id kind action display_label hfid }"

DELETE_OWNER = f"""
mutation DeleteOwner($id: String!) {{
    TestingOwnerDelete(data: {{id: $id}}) {{ {REPORT_FIELDS} }}
}}
"""

DELETE_VEHICLE = f"""
mutation DeleteVehicle($id: String!) {{
    TestingVehicleDelete(data: {{id: $id}}) {{ {REPORT_FIELDS} }}
}}
"""

DELETE_DEPOT = f"""
mutation DeleteDepot($id: String!) {{
    TestingDepotDelete(data: {{id: $id}}) {{ {REPORT_FIELDS} }}
}}
"""

DELETE_GROUP = f"""
mutation DeleteGroup($id: String!) {{
    CoreStandardGroupDelete(data: {{id: $id}}) {{ {REPORT_FIELDS} }}
}}
"""


@pytest.fixture
async def owner_schema(db: InfrahubDatabase, register_core_models_schema: None) -> None:
    await load_schema(db=db, schema=SchemaRoot(nodes=[OWNER, VEHICLE, PET, RESIDENCE, BADGE, DEPOT]))


async def create_node(db: InfrahubDatabase, branch: Branch, kind: str, **data: Any) -> Node:
    node = await Node.init(db=db, schema=kind, branch=branch)
    await node.new(db=db, **data)
    await node.save(db=db)
    return node


def entries_by_id(affected_nodes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    entries = {node["id"]: node for node in affected_nodes}
    assert len(entries) == len(affected_nodes)
    return entries


@pytest.mark.parametrize("on_user_branch", [False, True], ids=["default_branch", "user_branch"])
async def test_delete_lists_the_cascaded_nodes_and_the_peers_that_declare_the_relationship_back(
    db: InfrahubDatabase,
    default_branch: Branch,
    owner_schema: None,
    session_first_account: AccountSession,
    on_user_branch: bool,
) -> None:
    branch = await create_branch(db=db, branch_name="report-delete") if on_user_branch else default_branch
    home = await create_node(db=db, branch=branch, kind=RESIDENCE_KIND, name="Lakeside")
    garage = await create_node(db=db, branch=branch, kind=RESIDENCE_KIND, name="Depot")
    badge = await create_node(db=db, branch=branch, kind=BADGE_KIND, name="B-001")
    owner = await create_node(db=db, branch=branch, kind=OWNER_KIND, name="Alice", home=home, badge=badge)
    car = await create_node(db=db, branch=branch, kind=VEHICLE_KIND, name="Volvo", owner=owner, garage=garage)
    bike = await create_node(db=db, branch=branch, kind=VEHICLE_KIND, name="Bianchi", owner=owner)
    dog = await create_node(db=db, branch=branch, kind=PET_KIND, name="Rex", owner=owner)

    captured = await run_mutation_and_capture(
        db=db,
        branch=branch,
        account_session=session_first_account,
        source=DELETE_OWNER,
        variables={"id": owner.get_id()},
    )

    assert captured.errors is None
    assert captured.data
    affected_nodes = captured.data["TestingOwnerDelete"]["affected_nodes"]
    expected = {
        (owner.get_id(), "DELETED"),
        (car.get_id(), "DELETED"),
        (bike.get_id(), "DELETED"),
        (dog.get_id(), "DELETED"),
        (home.get_id(), "UPDATED"),
    }
    assert response_entries(affected_nodes=affected_nodes) == expected
    assert expected_entries_from_events(events=captured.events) == expected
    assert badge.get_id() not in entries_by_id(affected_nodes=affected_nodes)
    assert garage.get_id() not in entries_by_id(affected_nodes=affected_nodes)


async def test_delete_lists_each_cascaded_node_with_its_stored_labels(
    db: InfrahubDatabase,
    default_branch: Branch,
    owner_schema: None,
    session_first_account: AccountSession,
) -> None:
    owner = await create_node(db=db, branch=default_branch, kind=OWNER_KIND, name="Alice")
    car = await create_node(db=db, branch=default_branch, kind=VEHICLE_KIND, name="Volvo", owner=owner)
    dog = await create_node(db=db, branch=default_branch, kind=PET_KIND, name="Rex", owner=owner)

    captured = await run_mutation_and_capture(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=DELETE_OWNER,
        variables={"id": owner.get_id()},
    )

    assert captured.errors is None
    assert captured.data
    affected_nodes = captured.data["TestingOwnerDelete"]["affected_nodes"]
    assert response_entries(affected_nodes=affected_nodes) == expected_entries_from_events(events=captured.events)
    assert entries_by_id(affected_nodes=affected_nodes) == {
        owner.get_id(): {
            "id": owner.get_id(),
            "kind": OWNER_KIND,
            "action": "DELETED",
            "display_label": "Alice",
            "hfid": ["Alice"],
        },
        car.get_id(): {
            "id": car.get_id(),
            "kind": VEHICLE_KIND,
            "action": "DELETED",
            "display_label": "Volvo",
            "hfid": ["Volvo"],
        },
        dog.get_id(): {
            "id": dog.get_id(),
            "kind": PET_KIND,
            "action": "DELETED",
            "display_label": "Rex",
            "hfid": None,
        },
    }


async def test_delete_of_a_group_lists_the_group_and_each_member_with_its_labels(
    db: InfrahubDatabase,
    default_branch: Branch,
    owner_schema: None,
    session_first_account: AccountSession,
) -> None:
    car = await create_node(db=db, branch=default_branch, kind=VEHICLE_KIND, name="Volvo")
    bike = await create_node(db=db, branch=default_branch, kind=VEHICLE_KIND, name="Bianchi")
    group = await create_node(
        db=db, branch=default_branch, kind=InfrahubKind.STANDARDGROUP, name="fleet", members=[car, bike]
    )

    captured = await run_mutation_and_capture(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=DELETE_GROUP,
        variables={"id": group.get_id()},
    )

    assert captured.errors is None
    assert captured.data
    affected_nodes = captured.data["CoreStandardGroupDelete"]["affected_nodes"]
    assert response_entries(affected_nodes=affected_nodes) == expected_entries_from_events(events=captured.events)
    assert entries_by_id(affected_nodes=affected_nodes) == {
        group.get_id(): {
            "id": group.get_id(),
            "kind": InfrahubKind.STANDARDGROUP,
            "action": "DELETED",
            "display_label": "fleet",
            "hfid": ["fleet"],
        },
        car.get_id(): {
            "id": car.get_id(),
            "kind": VEHICLE_KIND,
            "action": "UPDATED",
            "display_label": "Volvo",
            "hfid": ["Volvo"],
        },
        bike.get_id(): {
            "id": bike.get_id(),
            "kind": VEHICLE_KIND,
            "action": "UPDATED",
            "display_label": "Bianchi",
            "hfid": ["Bianchi"],
        },
    }


async def test_delete_that_cascades_to_a_group_lists_each_member_without_labels(
    db: InfrahubDatabase,
    default_branch: Branch,
    owner_schema: None,
    session_first_account: AccountSession,
) -> None:
    car = await create_node(db=db, branch=default_branch, kind=VEHICLE_KIND, name="Volvo")
    bike = await create_node(db=db, branch=default_branch, kind=VEHICLE_KIND, name="Bianchi")
    group = await create_node(
        db=db, branch=default_branch, kind=InfrahubKind.STANDARDGROUP, name="fleet", members=[car, bike]
    )
    depot = await create_node(db=db, branch=default_branch, kind=DEPOT_KIND, name="North", fleets=[group])

    captured = await run_mutation_and_capture(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=DELETE_DEPOT,
        variables={"id": depot.get_id()},
    )

    assert captured.errors is None
    assert captured.data
    affected_nodes = captured.data["TestingDepotDelete"]["affected_nodes"]
    assert response_entries(affected_nodes=affected_nodes) == expected_entries_from_events(events=captured.events)
    assert entries_by_id(affected_nodes=affected_nodes) == {
        depot.get_id(): {
            "id": depot.get_id(),
            "kind": DEPOT_KIND,
            "action": "DELETED",
            "display_label": "North",
            "hfid": ["North"],
        },
        group.get_id(): {
            "id": group.get_id(),
            "kind": InfrahubKind.STANDARDGROUP,
            "action": "DELETED",
            "display_label": "fleet",
            "hfid": ["fleet"],
        },
        car.get_id(): {
            "id": car.get_id(),
            "kind": VEHICLE_KIND,
            "action": "UPDATED",
            "display_label": None,
            "hfid": None,
        },
        bike.get_id(): {
            "id": bike.get_id(),
            "kind": VEHICLE_KIND,
            "action": "UPDATED",
            "display_label": None,
            "hfid": None,
        },
    }


async def test_delete_of_a_group_member_lists_the_group_as_updated(
    db: InfrahubDatabase,
    default_branch: Branch,
    owner_schema: None,
    session_first_account: AccountSession,
) -> None:
    car = await create_node(db=db, branch=default_branch, kind=VEHICLE_KIND, name="Volvo")
    bike = await create_node(db=db, branch=default_branch, kind=VEHICLE_KIND, name="Bianchi")
    group = await create_node(
        db=db, branch=default_branch, kind=InfrahubKind.STANDARDGROUP, name="fleet", members=[car, bike]
    )

    captured = await run_mutation_and_capture(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=DELETE_VEHICLE,
        variables={"id": car.get_id()},
    )

    assert captured.errors is None
    assert captured.data
    affected_nodes = captured.data["TestingVehicleDelete"]["affected_nodes"]
    expected = {(car.get_id(), "DELETED"), (group.get_id(), "UPDATED")}
    assert response_entries(affected_nodes=affected_nodes) == expected
    assert expected_entries_from_events(events=captured.events) == expected


async def test_delete_of_a_node_that_does_not_exist_returns_the_not_found_error_and_no_list(
    db: InfrahubDatabase,
    default_branch: Branch,
    owner_schema: None,
    session_first_account: AccountSession,
) -> None:
    captured = await run_mutation_and_capture(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=DELETE_OWNER,
        variables={"id": "missing-owner"},
    )

    assert captured.errors is not None
    assert [error.message for error in captured.errors] == [
        "Unable to find the node missing-owner / TestingOwner in the database."
    ]
    assert captured.data == {"TestingOwnerDelete": None}
    assert captured.events == []
