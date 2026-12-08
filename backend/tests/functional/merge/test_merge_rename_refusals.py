from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.exceptions import GraphQLError

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import RelationshipCardinality
from infrahub.core.manager import NodeManager
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.schema import NodeExtensionSchema, RelationshipSchema, SchemaExtension, SchemaRoot
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeStepStatus
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.database.validation import verify_graph
from tests.helpers.schema import RACK_SCHEMA
from tests.helpers.schema.rack import CARD, POWER_SLOT, RACK
from tests.helpers.schema.tag import TAG
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.core.schema import NodeSchema
    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices

SCHEMA_FILE_VERSION = "1.0"
RACK_KIND = "TestingRack"
POWER_SLOT_KIND = "TestingPowerSlot"
CARD_KIND = "TestingCard"
TAG_KIND = "TestingTag"
CARD_NAMES = ["line-card-1", "line-card-2"]
TAG_DESCRIPTION = "blue"
SCHEMA_VERTEX_KINDS = ["SchemaNode", "SchemaGeneric", "SchemaAttribute", "SchemaRelationship"]


@dataclass(frozen=True)
class DefaultBranchDataset:
    """The nodes that the default branch holds before any scenario: one tag, and one rack with two power slots that hold a card each."""

    rack_id: str
    slot_ids: list[str]
    card_ids: list[str]
    """The cards, in the order of `CARD_NAMES`."""

    tag_id: str


def _schema_file(schema_root: SchemaRoot) -> dict[str, Any]:
    schema_root.version = SCHEMA_FILE_VERSION
    return schema_root.model_dump(exclude_unset=True)


def _rack_schema_file() -> dict[str, Any]:
    return _schema_file(RACK_SCHEMA.duplicate())


async def _rename_attribute(
    client: InfrahubClient, *, branch_name: str, definition: NodeSchema, name: str, new_name: str
) -> None:
    """Load a schema file on a branch that gives an attribute of a kind another name.

    Args:
        definition: The kind as the schema of the branch holds it, which the call changes.

    """
    attribute = definition.get_attribute(name=name)
    stored = registry.schema.get_node_schema(name=definition.kind, branch=branch_name, duplicate=False)
    attribute.id = stored.get_attribute(name=name).id
    attribute.name = new_name
    response = await client.schema.load(schemas=[_schema_file(SchemaRoot(nodes=[definition]))], branch=branch_name)
    assert response.errors == {}


async def _rename_kind(client: InfrahubClient, *, branch_name: str, definition: NodeSchema, new_name: str) -> None:
    """Load a schema file on a branch that gives a kind another name in its namespace.

    Args:
        definition: The kind as the schema of the branch holds it, which the call changes.

    """
    definition.id = registry.schema.get_node_schema(name=definition.kind, branch=branch_name, duplicate=False).id
    definition.name = new_name
    response = await client.schema.load(schemas=[_schema_file(SchemaRoot(nodes=[definition]))], branch=branch_name)
    assert response.errors == {}


async def _add_optional_relationship(
    client: InfrahubClient, *, branch_name: str, kind: str, name: str, peer: str
) -> None:
    """Load a schema file on a branch that adds an optional relationship to one peer to a kind."""
    extension = NodeExtensionSchema(
        kind=kind,
        relationships=[
            RelationshipSchema(name=name, peer=peer, optional=True, cardinality=RelationshipCardinality.ONE)
        ],
    )
    response = await client.schema.load(
        schemas=[_schema_file(SchemaRoot(extensions=SchemaExtension(nodes=[extension])))], branch=branch_name
    )
    assert response.errors == {}


async def _assert_merge_is_stored_as_refused(
    db: InfrahubDatabase, service: InfrahubServices, *, branch_name: str, refusal: str
) -> None:
    """Check that a refused merge left its branch open, stored its refusal, started no step and holds no write block."""
    async with db.start_session() as session:
        saved_branch = await Branch.get_by_name(db=session, name=branch_name)
        application = await build_merge_application_repository(db=session).get_latest_merge_application(
            source_branch=branch_name
        )
    assert saved_branch.status == BranchStatus.OPEN
    assert application is not None
    assert application.application.status is SchemaChangeApplicationStatus.REFUSED
    assert application.application.error == refusal
    assert len(application.steps) > 0
    assert {step.status for step in application.steps} == {SchemaChangeStepStatus.NOT_REACHED}
    assert await MergeWriteBlocker(cache=service.cache).get() is None


class TestMergeRefusals(TestInfrahubApp):
    """What refuses the merge of a branch through the `BranchMerge` mutation, and one rename that does not refuse it.

    The schema of the default branch is loaded as a schema file, so it is stored as a schema change, and each
    scenario creates a branch of its own from the default branch as the scenarios before it left it. The scenarios
    run in the order written: the version of a schema change in a refusal counts the schema files loaded before it.
    """

    @pytest.fixture(scope="class")
    async def default_branch_dataset(self, initialize_registry: None, client: InfrahubClient) -> DefaultBranchDataset:
        response = await client.schema.load(schemas=[_rack_schema_file()])
        assert response.errors == {}

        cards = []
        for name in CARD_NAMES:
            card = await client.create(kind=CARD_KIND, name=name)
            await card.save()
            cards.append(card)

        slots = []
        for position, card in enumerate(cards, start=1):
            slot = await client.create(kind=POWER_SLOT_KIND, name=f"slot-{position}", card=card)
            await slot.save()
            slots.append(slot)

        rack = await client.create(kind=RACK_KIND, name="rack-1", slots=slots)
        await rack.save()

        tag = await client.create(kind=TAG_KIND, name="tag-1", description=TAG_DESCRIPTION)
        await tag.save()

        return DefaultBranchDataset(
            rack_id=rack.id,
            slot_ids=[slot.id for slot in slots],
            card_ids=[card.id for card in cards],
            tag_id=tag.id,
        )

    async def test_conflict_on_a_data_node_refuses_the_merge_with_the_text_of_a_conflict(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        branch = await client.branch.create(branch_name="card-name-conflict")
        card_id = default_branch_dataset.card_ids[0]
        card_on_branch = await client.get(kind=CARD_KIND, id=card_id, branch=branch.name)
        card_on_branch.name.value = "line-card-1-branch"
        await card_on_branch.save()
        card_on_default_branch = await client.get(kind=CARD_KIND, id=card_id)
        card_on_default_branch.name.value = "line-card-1-main"
        await card_on_default_branch.save()

        with pytest.raises(GraphQLError) as refusal:
            await client.branch.merge(branch_name=branch.name)

        assert [error["message"] for error in refusal.value.errors] == [
            "Branch card-name-conflict contains conflicts with the default branch."
            " Please create a Proposed Change to resolve the conflicts or manually update them before merging."
        ]
        card_after = await client.get(kind=CARD_KIND, id=card_id)
        assert card_after.name.value == "line-card-1-main"
        async with db.start_session() as session:
            saved_branch = await Branch.get_by_name(db=session, name=branch.name)
            application = await build_merge_application_repository(db=session).get_latest_merge_application(
                source_branch=branch.name
            )
        assert saved_branch.status == BranchStatus.OPEN
        assert application is None
        assert await MergeWriteBlocker(cache=service.cache).get() is None
        await verify_graph(db=db, kinds=[CARD_KIND])

    async def test_value_changed_on_the_branch_for_an_attribute_that_the_default_branch_renamed_refuses_the_merge(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        branch = await client.branch.create(branch_name="tag-description-value")
        tag_id = default_branch_dataset.tag_id
        tag_on_branch = await client.get(kind=TAG_KIND, id=tag_id, branch=branch.name)
        tag_on_branch.description.value = "green"
        await tag_on_branch.save()
        await _rename_attribute(
            client,
            branch_name=registry.default_branch,
            definition=TAG.duplicate(),
            name="description",
            new_name="summary",
        )

        with pytest.raises(GraphQLError) as refusal:
            await client.branch.merge(branch_name=branch.name)

        expected = (
            "The default branch renamed the attribute 'description' of 'TestingTag' to 'summary', and the branch "
            f"changed its value on 1 node ({tag_id}). Rebase the branch, then set the value again under the name "
            "'summary'."
        )
        assert [error["message"] for error in refusal.value.errors] == [expected]
        tag_after = await NodeManager.get_one(db=db, id=tag_id, branch=registry.default_branch)
        assert tag_after is not None
        assert tag_after.get_attribute("summary").value == TAG_DESCRIPTION
        await _assert_merge_is_stored_as_refused(db, service, branch_name=branch.name, refusal=expected)
        await verify_graph(db=db, kinds=[TAG_KIND])

    async def test_value_changed_on_the_default_branch_for_an_attribute_that_the_branch_renamed_refuses_the_merge(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        branch = await client.branch.create(branch_name="card-name-renamed")
        card_id = default_branch_dataset.card_ids[1]
        await _rename_attribute(
            client, branch_name=branch.name, definition=CARD.duplicate(), name="name", new_name="title"
        )
        card_on_default_branch = await client.get(kind=CARD_KIND, id=card_id)
        card_on_default_branch.name.value = "line-card-2-main"
        await card_on_default_branch.save()

        with pytest.raises(GraphQLError) as refusal:
            await client.branch.merge(branch_name=branch.name)

        expected = (
            "The branch renamed the attribute 'name' of 'TestingCard' to 'title', and the default branch changed its "
            f"value on 1 node ({card_id}). Set the value of 'name' on the default branch back to its value when the "
            "branch was created, then set it under the name 'title' on the branch."
        )
        assert [error["message"] for error in refusal.value.errors] == [expected]
        card_after = await NodeManager.get_one(db=db, id=card_id, branch=registry.default_branch)
        assert card_after is not None
        assert card_after.get_attribute("name").value == "line-card-2-main"
        default_branch_card = registry.schema.get_node_schema(
            name=CARD_KIND, branch=registry.default_branch, duplicate=False
        )
        assert default_branch_card.attribute_names == ["name"]
        await _assert_merge_is_stored_as_refused(db, service, branch_name=branch.name, refusal=expected)
        await verify_graph(db=db, kinds=[CARD_KIND])

    async def test_node_created_on_the_branch_holds_its_value_under_the_name_that_the_default_branch_gave_the_attribute(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        branch = await client.branch.create(branch_name="card-created")
        card_on_branch = await client.create(kind=CARD_KIND, name="line-card-3", branch=branch.name)
        await card_on_branch.save()
        await _rename_attribute(
            client, branch_name=registry.default_branch, definition=CARD.duplicate(), name="name", new_name="label"
        )

        await client.branch.merge(branch_name=branch.name)

        async with db.start_session() as session:
            saved_branch = await Branch.get_by_name(db=session, name=branch.name)
        assert saved_branch.status == BranchStatus.MERGED
        cards = await NodeManager.get_many(
            db=db, branch=registry.default_branch, ids=[card_on_branch.id, *default_branch_dataset.card_ids]
        )
        assert {card_id: card.get_attribute("label").value for card_id, card in cards.items()} == {
            card_on_branch.id: "line-card-3",
            default_branch_dataset.card_ids[0]: "line-card-1-main",
            default_branch_dataset.card_ids[1]: "line-card-2-main",
        }
        await verify_graph(db=db, kinds=[CARD_KIND, *SCHEMA_VERTEX_KINDS])

    async def test_relationship_added_on_the_branch_to_a_kind_that_the_default_branch_renamed_refuses_the_merge(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        branch = await client.branch.create(branch_name="card-rack-relationship")
        await _add_optional_relationship(client, branch_name=branch.name, kind=CARD_KIND, name="rack", peer=RACK_KIND)
        await _rename_kind(client, branch_name=registry.default_branch, definition=RACK.duplicate(), new_name="Cabinet")

        with pytest.raises(GraphQLError) as refusal:
            await client.branch.merge(branch_name=branch.name)

        expected = (
            "Schema change 'testingrack_rename' (version 4): The relationship 'rack' of 'TestingCard' refers to the "
            "kind 'TestingRack', which the default branch renamed to 'TestingCabinet'. Rebase the branch."
        )
        assert [error["message"] for error in refusal.value.errors] == [expected]
        default_branch_card = registry.schema.get_node_schema(
            name=CARD_KIND, branch=registry.default_branch, duplicate=False
        )
        assert "rack" not in default_branch_card.relationship_names
        rack_after = await NodeManager.get_one(db=db, id=default_branch_dataset.rack_id, branch=registry.default_branch)
        assert rack_after is not None
        assert rack_after.get_kind() == "TestingCabinet"
        await _assert_merge_is_stored_as_refused(db, service, branch_name=branch.name, refusal=expected)
        await verify_graph(db=db, kinds=["TestingCabinet", CARD_KIND, *SCHEMA_VERTEX_KINDS])

    async def test_relationship_added_on_the_default_branch_to_a_kind_that_the_branch_renamed_refuses_the_merge(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        branch = await client.branch.create(branch_name="power-slot-renamed")
        await _rename_kind(client, branch_name=branch.name, definition=POWER_SLOT.duplicate(), new_name="BladeSlot")
        await _add_optional_relationship(
            client, branch_name=registry.default_branch, kind=TAG_KIND, name="power_slot", peer=POWER_SLOT_KIND
        )

        with pytest.raises(GraphQLError) as refusal:
            await client.branch.merge(branch_name=branch.name)

        expected = (
            "Schema change 'testingpowerslot_rename' (version 5): The relationship 'power_slot' of 'TestingTag' "
            "refers to the kind 'TestingPowerSlot', which the branch renamed to 'TestingBladeSlot'. Make the branch's "
            "changes again on a new branch without the rename."
        )
        assert [error["message"] for error in refusal.value.errors] == [expected]
        slots_after = await NodeManager.get_many(
            db=db, branch=registry.default_branch, ids=default_branch_dataset.slot_ids
        )
        assert {slot_id: slot.get_kind() for slot_id, slot in slots_after.items()} == dict.fromkeys(
            default_branch_dataset.slot_ids, POWER_SLOT_KIND
        )
        default_branch_schema = registry.schema.get_schema_branch(name=registry.default_branch)
        assert default_branch_schema.has(name=POWER_SLOT_KIND)
        assert not default_branch_schema.has(name="TestingBladeSlot")
        await _assert_merge_is_stored_as_refused(db, service, branch_name=branch.name, refusal=expected)
        await verify_graph(db=db, kinds=[POWER_SLOT_KIND, TAG_KIND, *SCHEMA_VERTEX_KINDS])

    async def test_attribute_renamed_on_the_default_branch_on_a_kind_that_the_branch_renamed_refuses_the_merge(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        branch = await client.branch.create(branch_name="tag-kind-renamed")
        tag_id = default_branch_dataset.tag_id
        tag_definition = TAG.duplicate()
        tag_definition.get_attribute(name="description").name = "summary"
        await _rename_kind(client, branch_name=branch.name, definition=tag_definition.duplicate(), new_name="Label")
        label_on_branch = await client.get(kind="TestingLabel", id=tag_id, branch=branch.name)
        label_on_branch.summary.value = "green"
        await label_on_branch.save()
        await _rename_attribute(
            client,
            branch_name=registry.default_branch,
            definition=tag_definition.duplicate(),
            name="summary",
            new_name="note",
        )

        with pytest.raises(GraphQLError) as refusal:
            await client.branch.merge(branch_name=branch.name)

        expected = (
            "Schema change 'testingtag_summary_update' (version 6): The default branch renamed the attribute 'summary' "
            "of 'TestingTag' to 'note', and the branch renamed the kind 'TestingTag' to 'TestingLabel'. Make the "
            "branch's changes again on a new branch without the rename."
        )
        assert [error["message"] for error in refusal.value.errors] == [expected]
        tag_after = await NodeManager.get_one(db=db, id=tag_id, branch=registry.default_branch)
        assert tag_after is not None
        assert tag_after.get_kind() == TAG_KIND
        assert tag_after.get_attribute("note").value == TAG_DESCRIPTION
        await _assert_merge_is_stored_as_refused(db, service, branch_name=branch.name, refusal=expected)
        await verify_graph(db=db, kinds=[TAG_KIND, *SCHEMA_VERTEX_KINDS])

    async def test_peer_added_on_the_default_branch_to_a_node_of_a_kind_that_the_branch_renamed_refuses_the_merge(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        branch = await client.branch.create(branch_name="tag-kind-renamed-to-marker")
        tag_id = default_branch_dataset.tag_id
        tag_definition = TAG.duplicate()
        tag_definition.get_attribute(name="description").name = "note"
        await _rename_kind(client, branch_name=branch.name, definition=tag_definition, new_name="Marker")
        await client.schema.all(branch=registry.default_branch, refresh=True)
        tag_on_default_branch = await client.get(kind=TAG_KIND, id=tag_id)
        tag_on_default_branch.power_slot = default_branch_dataset.slot_ids[0]
        await tag_on_default_branch.save()

        with pytest.raises(GraphQLError) as refusal:
            await client.branch.merge(branch_name=branch.name)

        expected = (
            "The branch renamed the kind 'TestingTag' to 'TestingMarker', and the default branch deleted, added an "
            "attribute to, removed an attribute from or changed the peers of 1 node of that kind "
            f"({tag_id}). Make the branch's changes again on a new branch without the rename."
        )
        assert [error["message"] for error in refusal.value.errors] == [expected]
        tag_after = await NodeManager.get_one(db=db, id=tag_id, branch=registry.default_branch)
        assert tag_after is not None
        assert tag_after.get_kind() == TAG_KIND
        assert (await tag_after.get_relationship("power_slot").get_peers(db=db)).keys() == {
            default_branch_dataset.slot_ids[0]
        }
        assert not registry.schema.get_schema_branch(name=registry.default_branch).has(name="TestingMarker")
        await _assert_merge_is_stored_as_refused(db, service, branch_name=branch.name, refusal=expected)
        await verify_graph(db=db, kinds=[TAG_KIND, POWER_SLOT_KIND, *SCHEMA_VERTEX_KINDS])
