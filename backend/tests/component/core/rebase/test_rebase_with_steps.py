"""The rebase of a branch that has schema changes, with and without schema changes on the default branch."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from graphql import graphql

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.graphql.initialization import prepare_graphql_params
from tests.component.core.rebase.changes_on_both_sides import (
    CHANGED_ON_THE_BRANCH,
    CHANGED_ON_THE_DEFAULT_BRANCH,
    CREATED_ON_THE_BRANCH,
    CREATED_ON_THE_DEFAULT_BRANCH_AFTER_ITS_LOADS,
    CREATED_ON_THE_DEFAULT_BRANCH_BEFORE_ITS_LOADS,
    UNCHANGED,
    change_both_sides,
)
from tests.component.core.rebase.helpers import USER_ID, build_context, build_orchestrator, rebase_branch
from tests.helpers.branch_edges import has_end_time, holds_previous_start_time, read_edges
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, schema_file
from tests.helpers.stored_attributes import read_stored_attribute_values

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fast_depends import Provider

    from infrahub.auth.session import AccountSession
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder
    from tests.component.core.rebase.helpers import CarBranch

CAR_KIND = "TestCar"
GARAGE_KIND = "TestingGarage"
COLOR = {"name": "color", "kind": "Text", "optional": True}
NOTE = {"name": "note", "kind": "Text", "optional": True}

REBASE_APPLICATION_QUERY = """
query($branch: String!) {
  InfrahubSchemaChangeRebaseApplication(branch: $branch) {
    type
    status
    target_branch
    source_branch
    branched_from
    at
    error
    steps {
      edges {
        node {
          position
          direction
          status
          schema_change { branch }
          migrations { edges { node { migration_name path status errors } } }
        }
      }
    }
  }
}
"""


def _car_file(*attributes: dict[str, Any], **properties: Any) -> dict[str, Any]:
    return kind_definition("Car", attributes=attributes, **{**properties, "namespace": "Test"})


async def _read_stored_schema(db: InfrahubDatabase, branch_name: str) -> SchemaBranch:
    return await registry.schema.load_schema_from_db(db=db, branch=await Branch.get_by_name(db=db, name=branch_name))


def _definitions(schema: SchemaBranch) -> dict[str, dict[str, Any]]:
    """Return the definition of every kind of a schema, with the IDs of the kind and of its elements."""
    return {kind: schema.get(name=kind, duplicate=False).model_dump() for kind in schema.all_names}


class TestRebaseOfABranchWithSchemaChanges:
    async def test_branch_keeps_its_stored_schema_and_its_ids_when_the_default_branch_has_no_schema_change(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        branch = (await car_branch_factory("own-schema-changes")).branch
        garage = kind_definition(
            "Garage",
            attributes=[{"name": "name", "kind": "Text", "unique": True}],
            relationships=[{"name": "cars", "peer": CAR_KIND, "cardinality": "many", "optional": True}],
        )
        for nodes in (
            [garage, _car_file({**COLOR, "label": "Paint"}, NOTE)],
            [_car_file({**COLOR, "label": "Body color"}, {**NOTE, "state": "absent"})],
            [_car_file(NOTE, human_friendly_id=["name__value", "color__value"])],
        ):
            await load_schema_on_branch(db=db, branch=branch, schema=SchemaRoot(**schema_file(*nodes)))
        before = await _read_stored_schema(db=db, branch_name=branch.name)
        orchestrator = await build_orchestrator(
            db=db, default_branch=default_branch_scope_class, branch=branch, cache=memory_cache
        )

        await orchestrator.rebase(context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID)

        after = await _read_stored_schema(db=db, branch_name=branch.name)
        assert after.get_node(name=CAR_KIND, duplicate=False).get_attribute(name="color").label == "Body color"
        assert _definitions(after) == _definitions(before)
        await verify_graph(db=db)

        with_other_ids = after.duplicate()
        for kind in (CAR_KIND, GARAGE_KIND):
            node = with_other_ids.get_node(name=kind)
            for element in [node, *node.attributes, *node.relationships]:
                element.id = None
            with_other_ids.set(name=kind, schema=node)
        assert _definitions(with_other_ids) != _definitions(after)
        assert SchemaCandidateComparer().differing_kinds(direct_load_schema=after, applied_schema=with_other_ids) == []


@dataclass(frozen=True)
class RebaseOfBothSides:
    branch: Branch
    """The stored branch after the rebase."""

    widget_ids: dict[str, str]
    """The ID of each widget, by its name."""

    branched_from_before: str
    started_after: Timestamp


class TestRebaseWithSchemaChangesOnBothSides:
    """Each side loaded two schema files, and created and changed widgets, before one rebase of the branch."""

    @pytest.fixture(scope="class")
    async def rebase_of_both_sides(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_schema_db_scope_class: None,
        dependency_provider_scope_class: Provider,
    ) -> RebaseOfBothSides:
        changes = await change_both_sides(
            db=db, default_branch=default_branch_scope_class, branch_name="changes-on-both-sides"
        )
        branched_from_before = changes.branch.get_branched_from()
        started_after = Timestamp()
        branch = await rebase_branch(
            db=db,
            default_branch=default_branch_scope_class,
            branch=changes.branch,
            dependency_provider=dependency_provider_scope_class,
        )
        return RebaseOfBothSides(
            branch=branch,
            widget_ids=changes.widget_ids,
            branched_from_before=branched_from_before,
            started_after=started_after,
        )

    async def test_branch_is_open_at_the_rebase_time_and_holds_no_trace_of_the_move(
        self, db: InfrahubDatabase, rebase_of_both_sides: RebaseOfBothSides
    ) -> None:
        branch = rebase_of_both_sides.branch

        assert branch.status is BranchStatus.OPEN
        assert (branch.rebase_started_at, branch.status_before_rebase) == (None, None)
        assert Timestamp(branch.get_branched_from()) > rebase_of_both_sides.started_after
        edges = (await read_edges(db=db, branch_name=branch.name)).values()
        assert min(edge.properties["from"] for edge in edges) == branch.branched_from
        assert [edge for edge in edges if holds_previous_start_time(edge)] == []
        assert [edge for edge in edges if has_end_time(edge) and edge.properties["to"] <= branch.branched_from] == []

    async def test_query_returns_one_applied_application_with_the_steps_of_the_default_branch_first(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        rebase_of_both_sides: RebaseOfBothSides,
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch = rebase_of_both_sides.branch
        gql_params = await prepare_graphql_params(
            db=db, branch=default_branch_scope_class, account_session=session_admin_scope_class
        )
        result = await graphql(
            schema=gql_params.schema,
            source=REBASE_APPLICATION_QUERY,
            context_value=gql_params.context,
            root_value=None,
            variable_values={"branch": branch.name},
        )

        assert result.errors is None
        assert result.data is not None
        application = result.data["InfrahubSchemaChangeRebaseApplication"]
        steps = [edge["node"] for edge in application.pop("steps")["edges"]]
        times = (Timestamp(application.pop("branched_from")), Timestamp(application.pop("at")))
        assert times == (Timestamp(rebase_of_both_sides.branched_from_before), Timestamp(branch.get_branched_from()))
        assert application == {
            "type": "REBASE",
            "status": "APPLIED",
            "target_branch": branch.name,
            "source_branch": default_branch_scope_class.name,
            "error": None,
        }
        assert [
            (
                step["position"],
                step["direction"],
                step["status"],
                step["schema_change"]["branch"],
                [edge["node"] for edge in step["migrations"]["edges"]],
            )
            for step in steps
        ] == [
            (
                position,
                direction,
                "APPLIED",
                source_branch,
                [{"migration_name": migration_name, "path": path, "status": "APPLIED", "errors": []}],
            )
            for position, direction, source_branch, migration_name, path in (
                (0, "DEFAULT_ON_BRANCH", "main", "node.attribute.add", "schema/TestingWidget/size"),
                (1, "DEFAULT_ON_BRANCH", "main", "attribute.name.update", "schema/TestingWidget/paint/name"),
                (2, "BRANCH_ON_DEFAULT", branch.name, "node.attribute.add", "schema/TestingWidget/weight"),
                (3, "BRANCH_ON_DEFAULT", branch.name, "node.attribute.remove", "schema/TestingWidget/note"),
            )
        ]

    async def test_every_widget_holds_its_values_in_the_schema_of_both_sides(
        self, db: InfrahubDatabase, rebase_of_both_sides: RebaseOfBothSides
    ) -> None:
        widget_ids = rebase_of_both_sides.widget_ids
        values = await read_stored_attribute_values(
            db=db, branch=rebase_of_both_sides.branch, node_ids=list(widget_ids.values())
        )

        assert {name: values[widget_id] for name, widget_id in widget_ids.items()} == {
            name: {"name": [name], "owner": [owner], "paint": ["red"], "size": [3], "weight": [7]}
            for name, owner in {
                UNCHANGED: "first",
                CHANGED_ON_THE_BRANCH: "third",
                CHANGED_ON_THE_DEFAULT_BRANCH: "default",
                CREATED_ON_THE_BRANCH: "first",
                CREATED_ON_THE_DEFAULT_BRANCH_BEFORE_ITS_LOADS: "first",
                CREATED_ON_THE_DEFAULT_BRANCH_AFTER_ITS_LOADS: "first",
            }.items()
        }

    async def test_graph_is_valid(self, db: InfrahubDatabase, rebase_of_both_sides: RebaseOfBothSides) -> None:
        await verify_graph(db=db)
