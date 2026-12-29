from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import MetadataOptions, RelationshipCardinality
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.node.payload_comparator import NodePayloadComparator
from infrahub.core.query.node import NodeListGetRelationshipsQuery, NodeListGetStoredLabelsQuery
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.pools.attribute_pool_applier_factory import build_attribute_pool_applier
from infrahub.profiles.data_reader import ProfileDataReader
from infrahub.profiles.node_applier import NodeProfilesApplier
from tests.helpers.db_query_counter import CountingInfrahubDatabase

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

SITE = NodeSchema(
    name="Site",
    namespace="Testing",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
)
TAG = NodeSchema(
    name="Label",
    namespace="Testing",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
)
CONTACT = GenericSchema(
    name="Contact",
    namespace="Testing",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
)
TEAM = NodeSchema(name="Team", namespace="Testing", inherit_from=["TestingContact"])
SERVER = NodeSchema(
    name="Server",
    namespace="Testing",
    human_friendly_id=["name__value"],
    attributes=[
        AttributeSchema(name="name", kind="Text", unique=True),
        AttributeSchema(name="description", kind="Text", optional=True),
        AttributeSchema(name="comment", kind="Text", optional=True),
        AttributeSchema(name="units", kind="Number", default_value=2),
        AttributeSchema(name="role", kind="Text", enum=["web", "database"], optional=True),
        AttributeSchema(name="address", kind="IPHost", optional=True),
        AttributeSchema(name="aliases", kind="List", optional=True),
        AttributeSchema(name="facts", kind="JSON", optional=True),
    ],
    relationships=[
        RelationshipSchema(
            name="site",
            identifier="server__site",
            peer=SITE.kind,
            optional=True,
            cardinality=RelationshipCardinality.ONE,
        ),
        RelationshipSchema(
            name="backup_site",
            identifier="server__backup_site",
            peer=SITE.kind,
            optional=True,
            cardinality=RelationshipCardinality.ONE,
        ),
        RelationshipSchema(
            name="protected_site",
            identifier="server__protected_site",
            peer=SITE.kind,
            optional=True,
            cardinality=RelationshipCardinality.ONE,
        ),
        RelationshipSchema(
            name="contact",
            identifier="server__contact",
            peer=CONTACT.kind,
            optional=True,
            cardinality=RelationshipCardinality.ONE,
        ),
        RelationshipSchema(
            name="labels",
            identifier="server__labels",
            peer=TAG.kind,
            optional=True,
            cardinality=RelationshipCardinality.MANY,
        ),
        RelationshipSchema(
            name="old_labels",
            identifier="server__old_labels",
            peer=TAG.kind,
            optional=True,
            cardinality=RelationshipCardinality.MANY,
        ),
    ],
)

SERVER_ID = "3b0f2a52-0f4e-4f4c-9d53-0c6d5a0d1001"
SITE_ID = "3b0f2a52-0f4e-4f4c-9d53-0c6d5a0d2001"
OTHER_SITE_ID = "3b0f2a52-0f4e-4f4c-9d53-0c6d5a0d2002"
TEAM_ID = "3b0f2a52-0f4e-4f4c-9d53-0c6d5a0d3001"
BLUE_ID = "3b0f2a52-0f4e-4f4c-9d53-0c6d5a0d4001"
RED_ID = "3b0f2a52-0f4e-4f4c-9d53-0c6d5a0d4002"
GREEN_ID = "3b0f2a52-0f4e-4f4c-9d53-0c6d5a0d4003"
UNKNOWN_ID = "3b0f2a52-0f4e-4f4c-9d53-0c6d5a0d9999"

SERVER_FIELDS: dict[str, Any] = {
    "name": {"value": "web1"},
    "description": {"value": "Front end"},
    "role": {"value": "web"},
    "address": {"value": "2001:db8::1/64"},
    "aliases": {"value": ["www", "shop"]},
    "facts": {"value": {"os": "linux", "cores": 8}},
    "site": {"id": SITE_ID},
    "protected_site": {"id": SITE_ID, "_relation__is_protected": True},
    "contact": {"id": TEAM_ID},
    "labels": [{"id": BLUE_ID}, {"id": RED_ID}],
}


@dataclass
class PayloadTestCase:
    name: str
    payload: dict[str, Any]


UNCHANGED_PAYLOADS: list[PayloadTestCase] = [
    PayloadTestCase(name="every_field_as_it_was_created", payload=SERVER_FIELDS),
    PayloadTestCase(name="only_the_identifiers_of_the_node", payload={"id": SERVER_ID, "hfid": ["web1"]}),
    PayloadTestCase(name="default_value_given_as_a_value", payload={"units": {"value": 2}}),
    PayloadTestCase(name="address_in_another_notation", payload={"address": {"value": "2001:DB8:0::1/64"}}),
    PayloadTestCase(name="null_value_of_an_empty_attribute", payload={"comment": {"value": None}}),
    PayloadTestCase(name="null_instead_of_an_attribute", payload={"description": None}),
    PayloadTestCase(name="unprotected_attribute", payload={"description": {"is_protected": False}}),
    PayloadTestCase(name="attribute_without_owner", payload={"description": {"owner": None}}),
    PayloadTestCase(name="peers_in_another_order", payload={"labels": [{"id": RED_ID}, {"id": BLUE_ID}]}),
    PayloadTestCase(name="peer_by_hfid", payload={"site": {"hfid": ["paris"]}}),
    PayloadTestCase(name="peer_by_id_without_pool", payload={"site": {"id": SITE_ID, "hfid": None, "from_pool": None}}),
    PayloadTestCase(name="peer_by_hfid_without_pool", payload={"site": {"hfid": ["paris"], "from_pool": None}}),
    PayloadTestCase(name="peers_by_id_and_by_hfid", payload={"labels": [{"hfid": ["red"]}, {"id": BLUE_ID}]}),
    PayloadTestCase(name="peer_by_hfid_and_kind", payload={"contact": {"hfid": ["operations"], "kind": "TestingTeam"}}),
    PayloadTestCase(name="protected_peer_by_id", payload={"protected_site": {"id": SITE_ID}}),
    PayloadTestCase(
        name="protected_peer_by_hfid",
        payload={"protected_site": {"hfid": ["paris"], "_relation__is_protected": True}},
    ),
    PayloadTestCase(name="null_instead_of_a_missing_peer", payload={"backup_site": None}),
    PayloadTestCase(name="empty_list_of_missing_peers", payload={"old_labels": []}),
]

CHANGED_PAYLOADS: list[PayloadTestCase] = [
    PayloadTestCase(name="other_value", payload={"description": {"value": "Back end"}}),
    PayloadTestCase(name="null_value_of_a_set_attribute", payload={"description": {"value": None}}),
    PayloadTestCase(name="same_items_in_another_order", payload={"aliases": {"value": ["shop", "www"]}}),
    PayloadTestCase(name="protected_attribute", payload={"description": {"value": "Front end", "is_protected": True}}),
    PayloadTestCase(name="attribute_with_an_owner", payload={"description": {"owner": TEAM_ID}}),
    PayloadTestCase(name="attribute_with_a_source", payload={"description": {"source": TEAM_ID}}),
    PayloadTestCase(name="other_peer", payload={"site": {"id": OTHER_SITE_ID}}),
    PayloadTestCase(name="other_peer_by_hfid", payload={"site": {"hfid": ["london"]}}),
    PayloadTestCase(name="first_peer", payload={"backup_site": {"id": SITE_ID}}),
    PayloadTestCase(name="null_instead_of_a_peer", payload={"site": None}),
    PayloadTestCase(name="empty_list_instead_of_peers", payload={"labels": []}),
    PayloadTestCase(name="one_peer_less", payload={"labels": [{"id": BLUE_ID}]}),
    PayloadTestCase(name="one_peer_more", payload={"labels": [{"id": BLUE_ID}, {"id": RED_ID}, {"id": GREEN_ID}]}),
    PayloadTestCase(name="one_other_peer", payload={"labels": [{"id": BLUE_ID}, {"id": GREEN_ID}]}),
    PayloadTestCase(
        name="peer_that_becomes_protected", payload={"site": {"id": SITE_ID, "_relation__is_protected": True}}
    ),
    PayloadTestCase(name="peer_that_gets_an_owner", payload={"site": {"id": SITE_ID, "_relation__owner": TEAM_ID}}),
    PayloadTestCase(name="protected_peer_reset_by_its_hfid", payload={"protected_site": {"hfid": ["paris"]}}),
]

UNDECIDED_PAYLOADS: list[PayloadTestCase] = [
    PayloadTestCase(name="reset_to_the_default_value", payload={"units": {"is_default": True}}),
    PayloadTestCase(name="attribute_from_a_pool", payload={"units": {"from_pool": {"id": UNKNOWN_ID}}}),
    PayloadTestCase(name="refused_value", payload={"units": {"value": "two"}}),
    PayloadTestCase(name="unknown_field", payload={"serial": {"value": "A1"}}),
    PayloadTestCase(name="unknown_peer", payload={"site": {"id": UNKNOWN_ID}}),
    PayloadTestCase(name="peer_from_a_pool", payload={"site": {"from_pool": {"id": UNKNOWN_ID}}}),
    PayloadTestCase(
        name="peer_and_a_pool", payload={"site": {"id": SITE_ID, "hfid": None, "from_pool": {"id": UNKNOWN_ID}}}
    ),
    PayloadTestCase(name="peer_without_identifier", payload={"site": {"_relation__is_protected": False}}),
    PayloadTestCase(name="same_peer_twice", payload={"labels": [{"id": BLUE_ID}, {"id": BLUE_ID}]}),
    PayloadTestCase(name="peer_of_a_generic_by_hfid_without_kind", payload={"contact": {"hfid": ["operations"]}}),
]


async def _load_server(db: InfrahubDatabase, branch: Branch) -> Node:
    return await NodeManager.get_one(
        db=db,
        id=SERVER_ID,
        kind=SERVER.kind,
        branch=branch,
        include_metadata=MetadataOptions.LINKED_NODES | MetadataOptions.TRACKING_POOL,
        raise_on_error=True,
    )


async def _update(db: InfrahubDatabase, branch: Branch, node: Node, payload: dict[str, Any]) -> bool:
    """Update the node the way a mutation does, and return whether something was written."""
    profiles_applier = NodeProfilesApplier(
        db=db, branch=branch, profile_data_reader=ProfileDataReader(db=db, branch=branch)
    )
    await node.from_graphql(
        db=db,
        data=payload,
        pool_applier=build_attribute_pool_applier(
            profiles_applier=profiles_applier, db=db, schema_branch=db.schema.get_schema_branch(name=branch.name)
        ),
    )
    await node.save(db=db, fields=[name for name in payload if name not in ("id", "hfid")])
    return node.node_changelog.has_changes


class TestNodePayloadComparator:
    @pytest.fixture(scope="class")
    async def server(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_models_schema_scope_class: None
    ) -> None:
        branch = default_branch_scope_class
        registry.schema.register_schema(
            schema=SchemaRoot(generics=[CONTACT], nodes=[SITE, TAG, TEAM, SERVER]), branch=branch.name
        )
        branch.update_schema_hash()

        for kind, node_id, name in (
            (SITE.kind, SITE_ID, "paris"),
            (SITE.kind, OTHER_SITE_ID, "london"),
            (TEAM.kind, TEAM_ID, "operations"),
            (TAG.kind, BLUE_ID, "blue"),
            (TAG.kind, RED_ID, "red"),
            (TAG.kind, GREEN_ID, "green"),
        ):
            node = await Node.init(db=db, schema=kind, branch=branch)
            await node.new(db=db, id=node_id, name=name)
            await node.save(db=db)

        server = await Node.init(db=db, schema=SERVER.kind, branch=branch)
        await server.new(db=db, id=SERVER_ID, **SERVER_FIELDS)
        await server.save(db=db)

    @pytest.fixture(scope="class")
    async def user_branch(self, db: InfrahubDatabase, server: None) -> Branch:
        return await create_branch(branch_name="change-server", db=db)

    @pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in UNCHANGED_PAYLOADS])
    async def test_an_update_with_an_unchanged_payload_writes_nothing(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, server: None, test_case: PayloadTestCase
    ) -> None:
        node = await _load_server(db=db, branch=default_branch_scope_class)
        comparator = NodePayloadComparator(db=db, branch=default_branch_scope_class)

        assert await comparator.is_unchanged(node=node, payload=test_case.payload) is True
        assert await _update(db=db, branch=default_branch_scope_class, node=node, payload=test_case.payload) is False

    @pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in CHANGED_PAYLOADS])
    async def test_a_payload_that_changes_the_node_is_not_unchanged(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, server: None, test_case: PayloadTestCase
    ) -> None:
        node = await _load_server(db=db, branch=default_branch_scope_class)
        comparator = NodePayloadComparator(db=db, branch=default_branch_scope_class)

        assert await comparator.is_unchanged(node=node, payload=test_case.payload) is False

    @pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in UNDECIDED_PAYLOADS])
    async def test_a_payload_that_only_the_update_can_judge_is_not_unchanged(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, server: None, test_case: PayloadTestCase
    ) -> None:
        node = await _load_server(db=db, branch=default_branch_scope_class)
        comparator = NodePayloadComparator(db=db, branch=default_branch_scope_class)

        assert await comparator.is_unchanged(node=node, payload=test_case.payload) is False

    async def test_comparing_leaves_the_node_as_it_was_read(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, server: None
    ) -> None:
        node = await _load_server(db=db, branch=default_branch_scope_class)
        comparator = NodePayloadComparator(db=db, branch=default_branch_scope_class)

        await comparator.is_unchanged(
            node=node, payload={"description": {"value": "Back end", "is_protected": True, "owner": TEAM_ID}}
        )

        description = node.get_attribute("description")
        assert description.value == "Front end"
        assert description.is_protected is False
        assert description.owner_id is None

    async def test_the_peers_are_read_in_one_query_after_the_attributes_match(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, server: None
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        node = await _load_server(db=db, branch=default_branch_scope_class)
        comparator = NodePayloadComparator(db=counting_db, branch=default_branch_scope_class)

        assert await comparator.is_unchanged(node=node, payload=SERVER_FIELDS) is True
        assert counting_db.query_counts == {NodeListGetRelationshipsQuery.name: 1}

        counting_db.reset_counts()
        peers_by_hfid = {"site": {"hfid": ["paris"]}, "labels": [{"hfid": ["blue"]}, {"hfid": ["red"]}]}
        assert await comparator.is_unchanged(node=node, payload=peers_by_hfid) is True
        assert counting_db.query_counts == {
            NodeListGetRelationshipsQuery.name: 1,
            NodeListGetStoredLabelsQuery.name: 1,
        }

        counting_db.reset_counts()
        assert (
            await comparator.is_unchanged(node=node, payload=SERVER_FIELDS | {"description": {"value": "x"}}) is False
        )
        assert not counting_db.query_counts

    async def test_a_value_inherited_from_the_default_branch_is_unchanged_on_a_branch(
        self, db: InfrahubDatabase, server: None, user_branch: Branch
    ) -> None:
        node = await _load_server(db=db, branch=user_branch)
        comparator = NodePayloadComparator(db=db, branch=user_branch)

        assert await comparator.is_unchanged(node=node, payload=SERVER_FIELDS) is True
        assert await _update(db=db, branch=user_branch, node=node, payload=SERVER_FIELDS) is False

    async def test_a_branch_is_compared_with_its_own_values(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, server: None
    ) -> None:
        branch = await create_branch(branch_name="move-server", db=db)
        node = await _load_server(db=db, branch=branch)
        moved = {"description": {"value": "Moved"}, "site": {"id": OTHER_SITE_ID}}
        assert await _update(db=db, branch=branch, node=node, payload=moved) is True

        for branch_to_compare, stored_payload, other_payload in (
            (branch, moved, {name: SERVER_FIELDS[name] for name in moved}),
            (default_branch_scope_class, {name: SERVER_FIELDS[name] for name in moved}, moved),
        ):
            comparator = NodePayloadComparator(db=db, branch=branch_to_compare)
            node = await _load_server(db=db, branch=branch_to_compare)
            assert await comparator.is_unchanged(node=node, payload=stored_payload) is True
            for name, value in other_payload.items():
                assert await comparator.is_unchanged(node=node, payload={name: value}) is False

    async def test_a_node_with_a_profile_is_never_unchanged(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, server: None
    ) -> None:
        branch = await create_branch(branch_name="profile-server", db=db)
        profile = await Node.init(db=db, schema=f"Profile{SERVER.kind}", branch=branch)
        await profile.new(db=db, profile_name="small", units=1)
        await profile.save(db=db)
        node = await _load_server(db=db, branch=branch)
        await node.get_relationship("profiles").update(db=db, data=[profile])
        await node.save(db=db)

        node = await _load_server(db=db, branch=branch)
        comparator = NodePayloadComparator(db=db, branch=branch)

        assert await comparator.is_unchanged(node=node, payload={"name": {"value": "web1"}}) is False
