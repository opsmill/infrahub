from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.database.validation import verify_graph
from tests.helpers.schema.rack import CARD, POWER_SLOT, RACK, SLOT
from tests.helpers.schema_load import store_default_branch_schema
from tests.helpers.test_app import TestInfrahubApp

from .shared import (
    CARD_KIND,
    POWER_SLOT_KIND,
    RACK_KIND,
    MergeApplication,
    MergeMigration,
    MergeStep,
    MergeValidation,
    attribute_names,
    attribute_values,
    create_node,
    kind_with,
    load_kinds,
    merge_refusal,
    read_merge_application,
    stored_attribute_names,
    stored_branch_status,
    with_attribute,
)

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices

TEXT: dict[str, Any] = {"kind": "Text", "optional": True}
NUMBER: dict[str, Any] = {"kind": "Number", "optional": True}


@dataclass(frozen=True)
class DefaultBranchDataset:
    """The nodes that the default branch holds before any scenario: one rack with two power slots that hold a card each."""

    card_ids: list[str]


class TestMergeOfSchemaChangesThatOneCalculationCombinedWrongly(TestInfrahubApp):
    """Merges whose schema changes give a wrong schema or wrong data when they are applied as one difference.

    Each scenario creates a branch of its own from the default branch as the scenarios before it left it, and the
    scenarios run in the order written: the version of a schema change counts the schema changes stored before it.
    """

    @pytest.fixture(scope="class")
    async def default_branch_dataset(
        self, db: InfrahubDatabase, initialize_registry: None, client: InfrahubClient
    ) -> DefaultBranchDataset:
        await store_default_branch_schema(db=db)
        slot = with_attribute(SLOT.model_dump(exclude_unset=True), name="serial", kind="Text", unique=True)
        card = with_attribute(
            with_attribute(CARD.model_dump(exclude_unset=True), name="vendor", **TEXT), name="model", **TEXT
        )
        rack = with_attribute(
            with_attribute(RACK.model_dump(exclude_unset=True), name="height", **NUMBER), name="position", **TEXT
        )
        await load_kinds(
            client,
            POWER_SLOT.model_dump(exclude_unset=True),
            card,
            rack,
            branch_name=registry.default_branch,
            generics=[slot],
        )

        card_ids = [
            await create_node(client, CARD_KIND, name=name, vendor=vendor, model=model)
            for name, vendor, model in (("card-1", "acme", "X1"), ("card-2", "globex", "X2"))
        ]
        slot_ids = [
            await create_node(client, POWER_SLOT_KIND, name=f"slot-{position}", serial=f"S{position}", card=card_id)
            for position, card_id in enumerate(card_ids, start=1)
        ]
        await create_node(client, RACK_KIND, name="rack-1", height=42, position="A1", slots=slot_ids)
        return DefaultBranchDataset(card_ids=card_ids)

    async def test_attribute_that_the_default_branch_adds_with_a_default_value_reaches_the_nodes_that_the_branch_created(
        self, db: InfrahubDatabase, client: InfrahubClient, default_branch_dataset: DefaultBranchDataset
    ) -> None:
        branch = await client.branch.create(branch_name="cards-created")
        for name in ("card-3", "card-4"):
            await create_node(client, CARD_KIND, branch_name=branch.name, name=name)
        await load_kinds(
            client,
            kind_with("Card", {"name": "asset_tag", "default_value": "unassigned", **TEXT}),
            branch_name=registry.default_branch,
        )

        await client.branch.merge(branch_name=branch.name)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00002_testingcard_asset_tag_add",
                    operations=["ELEMENT_ADD TestingCard.asset_tag"],
                    # The two cards that the branch created.
                    migrations=[
                        MergeMigration(name="node.attribute.add", path="schema/TestingCard/asset_tag", nbr_nodes=2)
                    ],
                )
            ],
            final_validations=[
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingCard/asset_tag")
            ],
        )
        assert attribute_names(CARD_KIND) == ["asset_tag", "model", "name", "vendor"]
        assert await attribute_values(db, CARD_KIND) == {
            "card-1": {"vendor": "acme", "model": "X1", "asset_tag": "unassigned"},
            "card-2": {"vendor": "globex", "model": "X2", "asset_tag": "unassigned"},
            "card-3": {"vendor": None, "model": None, "asset_tag": "unassigned"},
            "card-4": {"vendor": None, "model": None, "asset_tag": "unassigned"},
        }
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[CARD_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_attributes_that_the_default_branch_removed_merge_once_the_branch_removes_the_one_that_it_changed(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        height: dict[str, Any] = {"name": "height", **NUMBER}
        position: dict[str, Any] = {"name": "position", **TEXT}
        branch = await client.branch.create(branch_name="rack-attributes")
        await load_kinds(client, kind_with("Rack", {**height, "label": "Height in units"}), branch_name=branch.name)
        await load_kinds(client, kind_with("Rack", {**position, "state": "absent"}), branch_name=branch.name)
        await load_kinds(
            client,
            kind_with("Rack", {**height, "state": "absent"}, {**position, "state": "absent"}),
            branch_name=registry.default_branch,
        )

        messages = await merge_refusal(client, branch.name)

        refusal = (
            "Schema change 'testingrack_height_update' (version 3): The default branch removed the attribute "
            "'height' of 'TestingRack', which the branch changed. Remove it on the branch as well."
        )
        assert messages == [refusal]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="REFUSED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="NOT_REACHED",
                    schema_change="main:00003_testingrack_height_remove_and_1_more",
                    operations=["ELEMENT_REMOVE TestingRack.height"],
                    left_out=[("ELEMENT_REMOVE TestingRack.position", "ALREADY_REMOVED_ON_BRANCH")],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="NOT_REACHED",
                    schema_change="rack-attributes:00003_testingrack_height_update",
                    operations=["ELEMENT_PROPERTY TestingRack.height.label"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change="rack-attributes:00004_testingrack_position_remove",
                    left_out=[("ELEMENT_REMOVE TestingRack.position", "ALREADY_REMOVED_ON_DEFAULT_BRANCH")],
                ),
            ],
            error=refusal,
        )
        assert attribute_names(RACK_KIND) == ["name"]
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=service.cache).get() is None

        await load_kinds(client, kind_with("Rack", {**height, "state": "absent"}), branch_name=branch.name)
        await client.branch.merge(branch_name=branch.name)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="SKIPPED",
                    schema_change="main:00003_testingrack_height_remove_and_1_more",
                    left_out=[
                        ("ELEMENT_REMOVE TestingRack.height", "ALREADY_REMOVED_ON_BRANCH"),
                        ("ELEMENT_REMOVE TestingRack.position", "ALREADY_REMOVED_ON_BRANCH"),
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change="rack-attributes:00003_testingrack_height_update",
                    left_out=[("ELEMENT_PROPERTY TestingRack.height.label", "REMOVED_ON_DEFAULT_BRANCH")],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change="rack-attributes:00004_testingrack_position_remove",
                    left_out=[("ELEMENT_REMOVE TestingRack.position", "ALREADY_REMOVED_ON_DEFAULT_BRANCH")],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change="rack-attributes:00005_testingrack_height_remove",
                    left_out=[("ELEMENT_REMOVE TestingRack.height", "ALREADY_REMOVED_ON_DEFAULT_BRANCH")],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="node.attribute.remove", path="schema/TestingRack/height"),
                MergeValidation(constraint_name="node.attribute.remove", path="schema/TestingRack/position"),
            ],
        )
        assert attribute_names(RACK_KIND) == ["name"]
        assert await stored_attribute_names(db, RACK_KIND) == ["name"]
        assert await attribute_values(db, RACK_KIND) == {"rack-1": {}}
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[RACK_KIND, *INTERNAL_SCHEMA_NODE_KINDS])
