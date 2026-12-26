"""The validation of the data of both branches against the schema that combines their changes, before a rebase writes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.database.validation import verify_graph
from tests.component.core.agnostic_retirement.support import rebase_branch
from tests.component.core.rebase.refused_rebase import BranchEditor, rebase_and_read_refusal, sentences_of_refusal
from tests.helpers.schema_load import kind_definition
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

NAME: dict[str, Any] = {"name": "name", "kind": "Text"}
SLUG: dict[str, Any] = {"name": "slug", "kind": "Text"}
STATUS: dict[str, Any] = {"name": "status", "kind": "Dropdown", "choices": [{"name": "active"}, {"name": "retired"}]}

LETTERS = "^[a-z]+$"
LETTERS_AND_DIGITS = "^[a-z0-9]+$"
FIX_THE_NODES = "Fix the objects that fail these validations, and rebase the branch again."

ADDED_REGEX_BRANCH = "nodes-that-break-an-added-regex"
CHANGED_REGEX_BRANCH = "node-that-breaks-a-changed-regex"
MINIMUM_COUNT_BRANCH = "changed-minimum-count"
REMOVED_CHOICE_BRANCH = "removed-choice"


def _slug(regex: str) -> dict[str, Any]:
    return {**SLUG, "parameters": {"regex": regex}}


def _tags(min_count: int, max_count: int) -> dict[str, Any]:
    return {
        "name": "tags",
        "peer": "TestingTag",
        "cardinality": "many",
        "optional": True,
        "min_count": min_count,
        "max_count": max_count,
    }


class TestDataValidatedAgainstTheSchemaChangesOfBothBranches:
    """The tests share one database, and the default branch changed before the first one."""

    @pytest.fixture(scope="class")
    async def branches(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_schema_db_scope_class: None
    ) -> dict[str, BranchEditor]:
        """The branches, by their name."""
        default_branch = BranchEditor(db=db, branch=default_branch_scope_class)
        await default_branch.load(
            kind_definition("Site", attributes=[NAME, SLUG]),
            kind_definition("Rack", attributes=[NAME, _slug(LETTERS_AND_DIGITS)]),
            kind_definition("Tag", attributes=[NAME]),
            kind_definition("Port", attributes=[NAME], relationships=[_tags(min_count=1, max_count=2)]),
            kind_definition("Circuit", attributes=[NAME, STATUS]),
        )
        site = await create_and_save(
            db=db, branch=default_branch.branch, schema="TestingSite", name="paris", slug="paris"
        )
        branches = {
            name: BranchEditor(db=db, branch=await create_branch(db=db, branch_name=name))
            for name in (ADDED_REGEX_BRANCH, CHANGED_REGEX_BRANCH, MINIMUM_COUNT_BRANCH, REMOVED_CHOICE_BRANCH)
        }

        await default_branch.load(
            kind_definition("Site", attributes=[_slug(LETTERS)]),
            kind_definition("Rack", attributes=[_slug(LETTERS)]),
            kind_definition("Port", relationships=[_tags(min_count=1, max_count=3)]),
        )
        tags = [
            await create_and_save(db=db, branch=default_branch.branch, schema="TestingTag", name=name)
            for name in ("blue", "green", "red")
        ]
        await create_and_save(db=db, branch=default_branch.branch, schema="TestingPort", name="port", tags=tags)
        await create_and_save(
            db=db, branch=default_branch.branch, schema="TestingCircuit", name="circuit", status="retired"
        )

        added_regex_branch = branches[ADDED_REGEX_BRANCH]
        await added_regex_branch.set_value(site.id, "slug", "paris2")
        await create_and_save(db=db, branch=added_regex_branch.branch, schema="TestingSite", name="lyon", slug="lyon1")
        await create_and_save(
            db=db, branch=branches[CHANGED_REGEX_BRANCH].branch, schema="TestingRack", name="rack", slug="rack1"
        )
        await branches[MINIMUM_COUNT_BRANCH].load(
            kind_definition("Port", relationships=[_tags(min_count=2, max_count=2)])
        )
        await branches[REMOVED_CHOICE_BRANCH].load(
            kind_definition(
                "Circuit",
                attributes=[{**STATUS, "choices": [{"name": "active"}, {"name": "retired", "state": "absent"}]}],
            )
        )
        return branches

    @pytest.mark.parametrize(
        ("branch_name", "failed_nodes"),
        [
            pytest.param(ADDED_REGEX_BRANCH, "'TestingSite' failed for 2 objects", id=ADDED_REGEX_BRANCH),
            pytest.param(CHANGED_REGEX_BRANCH, "'TestingRack' failed for 1 object", id=CHANGED_REGEX_BRANCH),
        ],
    )
    async def test_node_of_the_branch_that_breaks_a_regex_of_the_default_branch_refuses_the_rebase(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        branches: dict[str, BranchEditor],
        dependency_provider: Provider,
        branch_name: str,
        failed_nodes: str,
    ) -> None:
        refusal = await rebase_and_read_refusal(
            db=db,
            default_branch=default_branch_scope_class,
            branch_name=branch_name,
            dependency_provider=dependency_provider,
        )

        assert sentences_of_refusal(refusal) == {
            "Cannot rebase because data constraints failed.",
            *[
                f"The validation {constraint} of the attribute 'slug' of {failed_nodes}."
                for constraint in (
                    "attribute.kind.update",
                    "attribute.parameters.regex.update",
                    "attribute.regex.update",
                )
            ],
            FIX_THE_NODES,
        }

    async def test_rebase_is_accepted_once_the_nodes_of_the_branch_match_the_added_regex(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        branches: dict[str, BranchEditor],
        dependency_provider: Provider,
    ) -> None:
        branch = branches[ADDED_REGEX_BRANCH]
        for site in await registry.manager.query(db=db, schema="TestingSite", branch=branch.branch):
            await branch.set_value(site.id, "slug", site.get_attribute("name").value)

        rebased = await rebase_branch(
            db=db,
            default_branch=default_branch_scope_class,
            branch=branch.branch,
            dependency_provider=dependency_provider,
        )

        assert rebased.branched_from != branch.branch.branched_from
        sites = await registry.manager.query(db=db, schema="TestingSite", branch=rebased)
        assert sorted(site.get_attribute("slug").value for site in sites) == ["lyon", "paris"]

    async def test_minimum_count_of_the_branch_is_validated_with_the_maximum_count_of_the_default_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        branches: dict[str, BranchEditor],
        dependency_provider: Provider,
    ) -> None:
        """The node of the default branch has more peers than the older maximum count, which the branch still holds."""
        branch = branches[MINIMUM_COUNT_BRANCH].branch

        rebased = await rebase_branch(
            db=db, default_branch=default_branch_scope_class, branch=branch, dependency_provider=dependency_provider
        )

        assert rebased.branched_from != branch.branched_from
        tags = (
            registry.schema.get_schema_branch(name=rebased.name)
            .get(name="TestingPort", duplicate=False)
            .get_relationship(name="tags")
        )
        assert (tags.min_count, tags.max_count) == (2, 3)

    async def test_node_of_the_default_branch_that_holds_a_choice_that_the_branch_removed_refuses_the_rebase(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        branches: dict[str, BranchEditor],
        dependency_provider: Provider,
    ) -> None:
        refusal = await rebase_and_read_refusal(
            db=db,
            default_branch=default_branch_scope_class,
            branch_name=REMOVED_CHOICE_BRANCH,
            dependency_provider=dependency_provider,
        )

        assert sentences_of_refusal(refusal) == {
            "The validation attribute.choices.update of the attribute 'status' of 'TestingCircuit' failed for 1 object. "
            "Cause: the change of 'choices' on the attribute 'status' of 'TestingCircuit'.",
            FIX_THE_NODES,
        }

    async def test_graph_is_valid(self, db: InfrahubDatabase, branches: dict[str, BranchEditor]) -> None:
        await verify_graph(db=db)
