"""The rebase after the default branch gave a new attribute the name that another attribute of the kind had before."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import NULL_VALUE
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.database.validation import verify_graph
from tests.component.core.rebase.helpers import rebase_branch
from tests.helpers.default_branch_changes import (
    CABLE_KIND,
    DOCUMENTATION,
    GADGET_KIND,
    LATER_ATTRIBUTE_CASES,
    SITE_KIND,
    VALUES_MESSAGE,
    LaterAttributeCase,
    change_the_schema_of_the_nodes_of_a_branch,
    read_attribute_values,
)

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "nodes-of-a-changed-schema"


@dataclass(frozen=True)
class RebasedNodes:
    """The branch after its rebase, and the ID of the node of each kind."""

    branch: Branch
    node_ids: dict[str, str]


class TestRebaseAfterTheDefaultBranchGaveANameToAnotherAttribute:
    """The default branch changed the schema of the nodes that the branch changed, and set the attributes that it added."""

    @pytest.fixture(scope="class")
    async def rebased_nodes(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        dependency_provider_scope_class: Provider,
    ) -> RebasedNodes:
        nodes = await change_the_schema_of_the_nodes_of_a_branch(
            db=db, default_branch=default_branch_scope_class, branch_name=BRANCH_NAME
        )
        branch = await rebase_branch(
            db=db,
            default_branch=default_branch_scope_class,
            branch=nodes.branch,
            dependency_provider=dependency_provider_scope_class,
        )
        return RebasedNodes(branch=branch, node_ids=nodes.node_ids)

    @pytest.mark.parametrize(
        "case",
        [
            pytest.param(
                case,
                id=case.name,
                marks=pytest.mark.xfail(
                    strict=True,
                    raises=pytest.RaisesExc(AssertionError, match=rf"^{VALUES_MESSAGE}\n"),
                    reason=case.actual_behavior,
                ),
            )
            for case in LATER_ATTRIBUTE_CASES
        ],
    )
    async def test_node_that_the_branch_changed_keeps_the_values_of_the_default_branch(
        self, db: InfrahubDatabase, rebased_nodes: RebasedNodes, case: LaterAttributeCase
    ) -> None:
        values = await read_attribute_values(
            db=db,
            branch=rebased_nodes.branch,
            node_id=rebased_nodes.node_ids[case.kind],
            attribute_name=case.attribute_name,
        )

        assert values == case.values, VALUES_MESSAGE

    @pytest.mark.xfail(
        strict=True,
        raises=pytest.RaisesExc(AssertionError, match=rf"^{VALUES_MESSAGE}\n"),
        reason=(
            "a step of the default branch migrates the nodes that the diff of the branch lists, and the diff does not "
            "list a kind that the branch added"
        ),
    )
    async def test_kind_added_on_the_branch_gets_the_property_that_the_default_branch_added_to_every_kind(
        self, db: InfrahubDatabase, rebased_nodes: RebasedNodes
    ) -> None:
        branch = rebased_nodes.branch
        kind_id = registry.schema.get_schema_branch(name=branch.name).get_node(name=GADGET_KIND).get_id()

        values = await read_attribute_values(db=db, branch=branch, node_id=kind_id, attribute_name=DOCUMENTATION)

        assert values == [NULL_VALUE], VALUES_MESSAGE

    async def test_graph_is_valid(self, db: InfrahubDatabase, rebased_nodes: RebasedNodes) -> None:
        await verify_graph(db=db, kinds=[CABLE_KIND, SITE_KIND, *INTERNAL_SCHEMA_NODE_KINDS])
