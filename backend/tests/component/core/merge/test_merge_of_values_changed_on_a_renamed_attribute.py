"""The merge of a branch when one side renamed an attribute and the other side changed its value."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
from infrahub.database.validation import verify_graph
from infrahub.exceptions import MergeSchemaChangesRefusedError
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.schema_load import kind_definition, renamed_attribute, schema_file, store_default_branch_schema
from tests.node_creation import create_and_save

from .helpers import latest_merge_application, merge_with_the_components_of_a_merge

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

USER_ID = "merge-user"
CARD = "TestingCard"
NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}


@dataclass(frozen=True)
class CardDataset:
    default_branch: Branch
    card_ids: dict[str, str]
    """The ID of each card that the default branch held before the branches, by its name."""


@pytest.mark.usefixtures("pinned_merge_failure_grace_period")
class TestMergeOfAValueChangedOnAnAttributeThatTheOtherSideRenamed:
    """The default branch holds two cards, and each test merges a branch of its own.

    The default branch keeps the changes of the tests before it.
    """

    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> CardDataset:
        default_branch = default_branch_scope_class
        await store_default_branch_schema(db=db, default_branch=default_branch)
        await load_schema_file(
            db=db, branch=default_branch, schema_file=schema_file(kind_definition("Card", attributes=[NAME]))
        )
        card_ids = {}
        for name in ("line-card-1", "line-card-2"):
            card_ids[name] = (await create_and_save(db=db, branch=default_branch, schema=CARD, name=name)).id
        return CardDataset(default_branch=default_branch, card_ids=card_ids)

    async def test_value_changed_on_the_default_branch_for_an_attribute_that_the_branch_renamed_refuses_the_merge(
        self, db: InfrahubDatabase, dataset: CardDataset, dependency_provider_scope_class: Provider
    ) -> None:
        """The stored diff also holds a conflict on the value, and the refusal for the rename comes first."""
        default_branch = dataset.default_branch
        card_id = dataset.card_ids["line-card-2"]
        branch = await create_branch(branch_name="card-name-renamed", db=db)
        await load_schema_file(
            db=db,
            branch=branch,
            schema_file=schema_file(
                kind_definition("Card", attributes=[renamed_attribute(branch, CARD, NAME, "title")])
            ),
        )
        card_on_default_branch = await NodeManager.get_one(
            db=db, branch=default_branch, id=card_id, raise_on_error=True
        )
        card_on_default_branch.get_attribute("name").value = "line-card-2-main"
        await card_on_default_branch.save(db=db)
        expected = (
            "The branch renamed the attribute 'name' of 'TestingCard' to 'title', and the default branch changed its "
            f"value on 1 node ({card_id}). Set the value of 'name' on the default branch back to its value when the "
            "branch was created, then set it under the name 'title' on the branch."
        )

        with pytest.raises(MergeSchemaChangesRefusedError, match=f"^{re.escape(expected)}$"):
            await merge_with_the_components_of_a_merge(
                compare_before_merge=True,
                db=db,
                branch=branch,
                default_branch=default_branch,
                dependency_provider=dependency_provider_scope_class,
                user_id=USER_ID,
            )

        application = await latest_merge_application(db=db, branch_name=branch.name)
        assert (application.application.status, application.application.error) == (
            SchemaChangeApplicationStatus.REFUSED,
            expected,
        )
        card_after = await NodeManager.get_one(db=db, branch=default_branch, id=card_id, raise_on_error=True)
        assert card_after.get_attribute("name").value == "line-card-2-main"
        assert registry.schema.get_node_schema(name=CARD, branch=default_branch, duplicate=False).attribute_names == [
            "name"
        ]

    async def test_node_created_on_the_branch_holds_its_value_under_the_name_that_the_default_branch_gave_the_attribute(
        self, db: InfrahubDatabase, dataset: CardDataset, dependency_provider_scope_class: Provider
    ) -> None:
        """The stored diff lists the value of the card that the branch created as changed, and the merge is not refused for it."""
        default_branch = dataset.default_branch
        branch = await create_branch(branch_name="card-created", db=db)
        created_on_branch = await create_and_save(db=db, branch=branch, schema=CARD, name="line-card-3")
        await load_schema_file(
            db=db,
            branch=default_branch,
            schema_file=schema_file(
                kind_definition("Card", attributes=[renamed_attribute(default_branch, CARD, NAME, "label")])
            ),
        )

        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider_scope_class,
            user_id=USER_ID,
        )

        card_ids = {**dataset.card_ids, "line-card-3": created_on_branch.id}
        cards = await NodeManager.get_many(db=db, branch=default_branch, ids=list(card_ids.values()))
        assert {name: cards[card_id].get_attribute("label").value for name, card_id in card_ids.items()} == {
            "line-card-1": "line-card-1",
            "line-card-2": "line-card-2-main",
            "line-card-3": "line-card-3",
        }
        await verify_graph(db=db, kinds=[CARD, *INTERNAL_SCHEMA_NODE_KINDS])
