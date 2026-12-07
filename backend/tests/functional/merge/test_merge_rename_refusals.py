from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.exceptions import GraphQLError

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.database.validation import verify_graph
from tests.helpers.schema import RACK_SCHEMA
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices

SCHEMA_FILE_VERSION = "1.0"
RACK_KIND = "TestingRack"
POWER_SLOT_KIND = "TestingPowerSlot"
CARD_KIND = "TestingCard"
CARD_NAMES = ["line-card-1", "line-card-2"]


@dataclass(frozen=True)
class DefaultBranchDataset:
    """The nodes that the default branch holds before any scenario: one rack, with two power slots that hold a card each."""

    rack_id: str
    slot_ids: list[str]
    card_ids: list[str]
    """The cards, in the order of `CARD_NAMES`."""


def _rack_schema_file() -> dict[str, Any]:
    schema_root = RACK_SCHEMA.duplicate()
    schema_root.version = SCHEMA_FILE_VERSION
    return schema_root.model_dump(exclude_unset=True)


class TestMergeRefusals(TestInfrahubApp):
    """What refuses the merge of a branch through the `BranchMerge` mutation.

    The schema of the default branch is loaded as a schema file, so it is stored as a schema change, and each
    scenario creates a branch of its own from the default branch as the scenarios before it left it.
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

        return DefaultBranchDataset(
            rack_id=rack.id, slot_ids=[slot.id for slot in slots], card_ids=[card.id for card in cards]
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
