"""A rebase that applies the schema changes of both branches as steps, through the API, and the merge that follows it."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.exceptions import GraphQLError
from infrahub_sdk.protocols import CoreProposedChange

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.registry import registry
from infrahub.database.validation import verify_graph
from infrahub.proposed_change.constants import ProposedChangeState
from tests.functional.schema_change.shared import (
    MergeStep,
    create_node,
    kind_with,
    load_kinds,
    read_merge_application,
    stored_branch_status,
    with_attribute_property,
    with_renamed_attribute,
    without_attribute,
)
from tests.helpers.branch_state import read_branch_state
from tests.helpers.constants import PREFECT_EVENT_WAIT_SECONDS
from tests.helpers.failing_migration import MigrationFailure, failing_migration
from tests.helpers.schema_load import store_default_branch_schema
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "schema-changes-on-both-sides"
SELECTING_BRANCH = "label-selected-for-the-branch"
AGREEING_BRANCH = "label-of-the-default-branch-loaded"

WIDGET_KIND = "TestingWidget"
VALVE_KIND = "TestingValve"
GAUGE_KIND = "TestingGauge"

NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
OWNER: dict[str, Any] = {"name": "owner", "kind": "Text", "optional": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
NOTE: dict[str, Any] = {"name": "note", "kind": "Text", "optional": True}
SIZE: dict[str, Any] = {"name": "size", "kind": "Number", "optional": True, "default_value": 3}
WEIGHT: dict[str, Any] = {"name": "weight", "kind": "Number", "optional": True, "default_value": 7}


def _computed_attribute(name: str, jinja2_template: str) -> dict[str, Any]:
    return {
        "name": name,
        "kind": "Text",
        "optional": True,
        "read_only": True,
        "computed_attribute": {"kind": "Jinja2", "jinja2_template": jinja2_template},
    }


CODE = _computed_attribute("code", "{{ name__value }}-{{ size__value }}")
SUMMARY = _computed_attribute("summary", "{{ name__value }} of {{ owner__value }}")
WIDGET = kind_with("Widget", NAME, OWNER, COLOR, NOTE)

UNCHANGED = "unchanged"
CHANGED_ON_THE_BRANCH = "changed-on-the-branch"
CREATED_ON_THE_BRANCH = "created-on-the-branch"
CREATED_ON_THE_DEFAULT_BRANCH = "created-on-the-default-branch"

LABEL_OF_THE_BRANCH = "Paint"
LABEL_OF_THE_DEFAULT_BRANCH = "Finish"

REBASE_APPLICATION_QUERY = """
query Application($branch: String!) {
  InfrahubSchemaChangeRebaseApplication(branch: $branch) {
    type
    status
    target_branch
    source_branch
    error
    steps {
      edges {
        node {
          position
          direction
          status
          schema_change { name branch }
          left_out_operations { reason operation { kind element_name property_name } }
          migrations { edges { node { migration_name path status } } }
        }
      }
    }
  }
}
"""

REBASE_EVENT_QUERY = """
query RebaseEvent($branch: String!) {
  InfrahubEvent(event_type_filter: { branch_rebased: { branches: [$branch] } }) {
    edges { node { id } }
  }
}
"""

EVENTS_OF_THE_REBASE_QUERY = """
query EventsOfTheRebase($parent_id: String!) {
  InfrahubEvent(parent__ids: [$parent_id]) {
    edges {
      node {
        event
        branch
        primary_node { id kind }
        ... on NodeMutatedEvent { attributes { name value } }
      }
    }
  }
}
"""

CONFLICTS_QUERY = """
query Conflicts($branch: String!) {
  DiffTree(branch: $branch, filters: { status: { excludes: UNCHANGED } }) {
    nodes { attributes { name conflict { uuid base_branch_value diff_branch_value } } }
  }
}
"""

RESOLVE_CONFLICT_MUTATION = """
mutation Resolve($id: String!) {
  ResolveDiffConflict(data: { conflict_id: $id, selected_branch: DIFF_BRANCH }) { ok }
}
"""


@dataclass(frozen=True)
class RebaseStep:
    direction: str
    status: str
    schema_change: str
    """The branch and the name of the schema change of the step, as `<branch>:<name>`."""

    migrations: tuple[str, ...] = ()
    """Each migration of the step, as `<name> <path>`."""

    left_out: tuple[tuple[str, str], ...] = ()
    """Each operation that the step does not apply, as `<kind>.<element>.<property>`, with its reason."""


@dataclass(frozen=True)
class RebaseApplication:
    type: str
    status: str
    target_branch: str
    source_branch: str
    error: str | None
    steps: list[RebaseStep]


async def _read_rebase_application(client: InfrahubClient, branch_name: str) -> RebaseApplication:
    result = await client.execute_graphql(query=REBASE_APPLICATION_QUERY, variables={"branch": branch_name})
    application = result["InfrahubSchemaChangeRebaseApplication"]
    steps = [edge["node"] for edge in application.pop("steps")["edges"]]
    assert [step["position"] for step in steps] == list(range(len(steps)))
    return RebaseApplication(
        **application,
        steps=[
            RebaseStep(
                direction=step["direction"],
                status=step["status"],
                schema_change=f"{step['schema_change']['branch']}:{step['schema_change']['name']}",
                migrations=tuple(
                    f"{edge['node']['migration_name']} {edge['node']['path']}" for edge in step["migrations"]["edges"]
                ),
                left_out=tuple(
                    (
                        ".".join(left_out["operation"][key] for key in ("kind", "element_name", "property_name")),
                        left_out["reason"],
                    )
                    for left_out in step["left_out_operations"]
                ),
            )
            for step in steps
        ],
    )


async def _read_nodes(client: InfrahubClient, kind: str, *, branch_name: str) -> dict[str, dict[str, Any]]:
    """Return the value of every attribute except the name of each node of a kind, by the name of the node."""
    schema = await client.schema.get(kind=kind, branch=branch_name, refresh=True)
    return {
        node.name.value: {name: getattr(node, name).value for name in schema.attribute_names if name != "name"}
        for node in await client.all(kind=kind, branch=branch_name)
    }


async def _set_owner(client: InfrahubClient, *, branch_name: str, name: str, owner: str) -> None:
    await client.schema.get(kind=WIDGET_KIND, branch=branch_name, refresh=True)
    widget = await client.get(kind=WIDGET_KIND, name__value=name, branch=branch_name)
    widget.owner.value = owner
    await widget.save()


async def _stored_color_label(db: InfrahubDatabase, kind: str, *, branch_name: str) -> str | None:
    """Return the label of `color` as the database stores it for a branch."""
    branch = await registry.get_branch(db=db, branch=branch_name)
    stored_schema = await registry.schema.load_schema_from_db(db=db, branch=branch)
    return stored_schema.get(name=kind, duplicate=False).get_attribute(name="color").label


async def _read_attributes_in_the_events_of_the_rebase(client: InfrahubClient, branch_name: str) -> dict[str, set[str]]:
    """Return the attributes that the events of the one rebase of a branch name for each widget, by the ID of the widget."""
    rebases = await client.execute_graphql(query=REBASE_EVENT_QUERY, variables={"branch": branch_name})
    attributes: defaultdict[str, set[str]] = defaultdict(set)
    for edge in rebases["InfrahubEvent"]["edges"]:
        result = await client.execute_graphql(
            query=EVENTS_OF_THE_REBASE_QUERY, variables={"parent_id": edge["node"]["id"]}
        )
        for child in result["InfrahubEvent"]["edges"]:
            node = child["node"]
            if node["primary_node"]["kind"] == WIDGET_KIND:
                attributes[node["primary_node"]["id"]].update(attribute["name"] for attribute in node["attributes"])
    return dict(attributes)


class TestRebaseWithSteps(TestInfrahubApp):
    """The tests share one default branch and run in order.

    The first tests rebase one branch, which fails once, then merge it. The last two each rebase and merge a branch
    that changed the same label as the default branch.
    """

    @pytest.fixture(scope="class")
    async def base_schema(self, db: InfrahubDatabase, initialize_registry: None, client: InfrahubClient) -> None:
        await store_default_branch_schema(db=db)
        await load_kinds(
            client,
            WIDGET,
            kind_with("Valve", NAME, COLOR),
            kind_with("Gauge", NAME, COLOR),
            branch_name=registry.default_branch,
        )

    @pytest.fixture(scope="class")
    async def widget_ids(self, base_schema: None, client: InfrahubClient) -> dict[str, str]:
        """The ID of each widget, by its name, after two schema loads on each branch.

        The default branch adds `size` and the computed attribute `code`, then renames `color` to `paint`. The branch
        adds `weight` and the computed attribute `summary`, then removes `note`.
        """
        main = registry.default_branch
        ids: dict[str, str] = {}
        for name in (UNCHANGED, CHANGED_ON_THE_BRANCH):
            ids[name] = await create_node(client, WIDGET_KIND, name=name, owner="first", color="red")
        await client.branch.create(branch_name=BRANCH_NAME)

        await load_kinds(client, kind_with("Widget", SIZE, CODE), branch_name=main)
        renamed = with_renamed_attribute(kind_with("Widget", COLOR), branch_name=main, name="color", new_name="paint")
        await load_kinds(client, renamed, branch_name=main)
        ids[CREATED_ON_THE_DEFAULT_BRANCH] = await create_node(
            client, WIDGET_KIND, name=CREATED_ON_THE_DEFAULT_BRANCH, owner="first", paint="red"
        )

        await load_kinds(client, kind_with("Widget", WEIGHT, SUMMARY), branch_name=BRANCH_NAME)
        await _set_owner(client, branch_name=BRANCH_NAME, name=CHANGED_ON_THE_BRANCH, owner="branch")
        ids[CREATED_ON_THE_BRANCH] = await create_node(
            client, WIDGET_KIND, branch_name=BRANCH_NAME, name=CREATED_ON_THE_BRANCH, owner="first", color="red"
        )
        await load_kinds(client, without_attribute(kind_with("Widget", NOTE), "note"), branch_name=BRANCH_NAME)
        return ids

    async def test_rebase_that_fails_in_a_step_is_rolled_back_and_the_branch_accepts_a_write(
        self, db: InfrahubDatabase, client: InfrahubClient, widget_ids: dict[str, str]
    ) -> None:
        before = await read_branch_state(db=db, branch_name=BRANCH_NAME)
        nodes_before = await _read_nodes(client, WIDGET_KIND, branch_name=BRANCH_NAME)
        failure = MigrationFailure(
            kind=WIDGET_KIND, field_name="weight", error="The migration stopped", after_writes=True
        )

        with failing_migration(failure=failure), pytest.raises(GraphQLError) as exc_info:
            await client.branch.rebase(branch_name=BRANCH_NAME)

        [error] = [item["message"] for item in exc_info.value.errors]
        assert error == (
            f"Failed to rebase branch '{BRANCH_NAME}': the schema change 'testingwidget_summary_add_and_1_more' (version 2) "
            "failed in the migration node.attribute.add on schema/TestingWidget/weight. The rebase was rolled back and the "
            "branch is unchanged. Rebase the branch again."
        )
        assert await read_branch_state(db=db, branch_name=BRANCH_NAME) == before
        assert await _read_nodes(client, WIDGET_KIND, branch_name=BRANCH_NAME) == nodes_before
        application = await _read_rebase_application(client, BRANCH_NAME)
        assert (application.status, application.error) == ("ROLLED_BACK", error)
        assert [step.status for step in application.steps] == ["ROLLED_BACK", "ROLLED_BACK", "FAILED", "NOT_REACHED"]

        await _set_owner(client, branch_name=BRANCH_NAME, name=CREATED_ON_THE_BRANCH, owner="second")

        assert await _read_nodes(client, WIDGET_KIND, branch_name=BRANCH_NAME) == {
            **nodes_before,
            CREATED_ON_THE_BRANCH: {
                "owner": "second",
                "color": "red",
                "weight": 7,
                "summary": f"{CREATED_ON_THE_BRANCH} of second",
            },
        }
        await verify_graph(db=db)

    async def test_rebase_applies_the_schema_changes_of_both_branches_as_steps(
        self, db: InfrahubDatabase, client: InfrahubClient, widget_ids: dict[str, str]
    ) -> None:
        """Each widget has a value for the computed attribute that the other branch added."""
        assert await client.branch.rebase(branch_name=BRANCH_NAME)

        assert await _read_rebase_application(client, BRANCH_NAME) == RebaseApplication(
            type="REBASE",
            status="APPLIED",
            target_branch=BRANCH_NAME,
            source_branch="main",
            error=None,
            steps=[
                RebaseStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00002_testingwidget_code_add_and_1_more",
                    migrations=(
                        "node.attribute.add schema/TestingWidget/code",
                        "node.attribute.add schema/TestingWidget/size",
                    ),
                ),
                RebaseStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00003_testingwidget_color_update",
                    migrations=("attribute.name.update schema/TestingWidget/paint/name",),
                ),
                RebaseStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change=f"{BRANCH_NAME}:00004_testingwidget_summary_add_and_1_more",
                    migrations=(
                        "node.attribute.add schema/TestingWidget/summary",
                        "node.attribute.add schema/TestingWidget/weight",
                    ),
                ),
                RebaseStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change=f"{BRANCH_NAME}:00005_testingwidget_note_remove",
                    migrations=("node.attribute.remove schema/TestingWidget/note",),
                ),
            ],
        )
        assert await stored_branch_status(db, BRANCH_NAME) is BranchStatus.OPEN
        assert await _read_nodes(client, WIDGET_KIND, branch_name=BRANCH_NAME) == {
            name: {
                "owner": owner,
                "paint": "red",
                "size": 3,
                "code": f"{name}-3",
                "weight": 7,
                "summary": f"{name} of {owner}",
            }
            for name, owner in (
                (UNCHANGED, "first"),
                (CHANGED_ON_THE_BRANCH, "branch"),
                (CREATED_ON_THE_BRANCH, "second"),
                (CREATED_ON_THE_DEFAULT_BRANCH, "first"),
            )
        }
        await verify_graph(db=db)

    async def test_events_of_the_rebase_name_the_attributes_that_the_schema_changes_of_both_branches_changed(
        self, client: InfrahubClient, widget_ids: dict[str, str]
    ) -> None:
        """No event names `color`, which the rebased branch holds as `paint`."""
        changed_by_the_default_branch = {"size", "code", "paint"}
        changed_by_the_branch = {"weight", "summary", "note"}
        expected = {
            UNCHANGED: changed_by_the_default_branch | changed_by_the_branch,
            CHANGED_ON_THE_BRANCH: changed_by_the_default_branch | changed_by_the_branch | {"owner"},
            CREATED_ON_THE_BRANCH: {"name", "owner", "paint", "weight", "summary"},
            CREATED_ON_THE_DEFAULT_BRANCH: {"name", "owner", "paint", "size", "code"},
        }

        for _ in range(PREFECT_EVENT_WAIT_SECONDS):
            attributes = await _read_attributes_in_the_events_of_the_rebase(client, BRANCH_NAME)
            missing = {name: names - attributes.get(widget_ids[name], set()) for name, names in expected.items()}
            if not any(missing.values()):
                break
            await asyncio.sleep(1)

        assert missing == {name: set() for name in expected}
        assert "color" not in set().union(*attributes.values())

    async def test_merge_after_the_rebase_applies_only_the_schema_changes_of_the_branch(
        self, db: InfrahubDatabase, client: InfrahubClient, widget_ids: dict[str, str]
    ) -> None:
        nodes_of_the_branch = await _read_nodes(client, WIDGET_KIND, branch_name=BRANCH_NAME)

        assert await client.branch.merge(branch_name=BRANCH_NAME)

        merge = await read_merge_application(client=client, db=db, source_branch=BRANCH_NAME)
        assert merge.status == "APPLIED"
        assert [(step.direction, step.schema_change, step.operations) for step in merge.steps] == [
            (
                "BRANCH_ON_DEFAULT",
                "main:00004_testingwidget_summary_add_and_1_more",
                ["ELEMENT_ADD TestingWidget.summary", "ELEMENT_ADD TestingWidget.weight"],
            ),
            ("BRANCH_ON_DEFAULT", "main:00005_testingwidget_note_remove", ["ELEMENT_REMOVE TestingWidget.note"]),
        ]
        assert await _read_nodes(client, WIDGET_KIND, branch_name=registry.default_branch) == nodes_of_the_branch
        assert await stored_branch_status(db, BRANCH_NAME) is BranchStatus.MERGED
        await verify_graph(db=db)

    @pytest.fixture(scope="class")
    async def conflicting_branches(self, base_schema: None, client: InfrahubClient) -> None:
        """Two branches, each of which gave `color` of one kind another label than the default branch gave it."""
        cases = ((SELECTING_BRANCH, "Valve"), (AGREEING_BRANCH, "Gauge"))
        for branch_name, _ in cases:
            await client.branch.create(branch_name=branch_name)
        for branch_name, kind_name in cases:
            definition = kind_with(kind_name, {**COLOR, "label": LABEL_OF_THE_BRANCH})
            await load_kinds(client, definition, branch_name=branch_name)
            await load_kinds(
                client,
                with_attribute_property(definition, "color", label=LABEL_OF_THE_DEFAULT_BRANCH),
                branch_name=registry.default_branch,
            )

    async def test_label_of_the_branch_reaches_the_default_branch_when_the_conflict_is_resolved_for_the_branch(
        self, db: InfrahubDatabase, client: InfrahubClient, conflicting_branches: None
    ) -> None:
        """The reviewer resolves the conflict of a proposed change, which is merged after the rebase of its branch."""
        proposed_change = await client.create(
            kind=CoreProposedChange,
            data={"source_branch": SELECTING_BRANCH, "destination_branch": "main", "name": SELECTING_BRANCH},
        )
        await proposed_change.save()
        diff = await client.execute_graphql(query=CONFLICTS_QUERY, variables={"branch": SELECTING_BRANCH})
        [(attribute_name, conflict)] = [
            (attribute["name"], attribute["conflict"])
            for node in diff["DiffTree"]["nodes"]
            for attribute in node["attributes"]
            if attribute["conflict"]
        ]
        conflict_id = conflict.pop("uuid")
        assert (attribute_name, conflict) == (
            "label",
            {"base_branch_value": LABEL_OF_THE_DEFAULT_BRANCH, "diff_branch_value": LABEL_OF_THE_BRANCH},
        )
        await client.execute_graphql(query=RESOLVE_CONFLICT_MUTATION, variables={"id": conflict_id})

        assert await client.branch.rebase(branch_name=SELECTING_BRANCH)

        assert (await _read_rebase_application(client, SELECTING_BRANCH)).steps == [
            RebaseStep(
                direction="DEFAULT_ON_BRANCH",
                status="SKIPPED",
                schema_change="main:00006_testingvalve_color_update",
                left_out=(("TestingValve.color.label", "CONFLICT_RESOLVED_FOR_BRANCH"),),
            ),
            RebaseStep(
                direction="DEFAULT_ON_BRANCH",
                status="APPLIED",
                schema_change="main:00007_testinggauge_color_update",
            ),
            RebaseStep(
                direction="BRANCH_ON_DEFAULT",
                status="APPLIED",
                schema_change=f"{SELECTING_BRANCH}:00008_testingvalve_color_update",
            ),
        ]
        assert await _stored_color_label(db, VALVE_KIND, branch_name=SELECTING_BRANCH) == LABEL_OF_THE_BRANCH

        proposed_change.state.value = ProposedChangeState.MERGED.value
        await proposed_change.save()

        merge = await read_merge_application(client=client, db=db, source_branch=SELECTING_BRANCH)
        assert merge.status == "APPLIED"
        assert merge.steps == [
            MergeStep(
                direction="BRANCH_ON_DEFAULT",
                status="APPLIED",
                schema_change="main:00008_testingvalve_color_update",
                operations=["ELEMENT_PROPERTY TestingValve.color.label"],
            ),
        ]
        assert await _stored_color_label(db, VALVE_KIND, branch_name=registry.default_branch) == LABEL_OF_THE_BRANCH
        assert await stored_branch_status(db, SELECTING_BRANCH) is BranchStatus.MERGED

    async def test_default_branch_keeps_its_label_when_the_branch_loads_it_before_the_rebase(
        self, db: InfrahubDatabase, client: InfrahubClient, conflicting_branches: None
    ) -> None:
        await load_kinds(
            client,
            kind_with("Gauge", {**COLOR, "label": LABEL_OF_THE_DEFAULT_BRANCH}),
            branch_name=AGREEING_BRANCH,
        )

        assert await client.branch.rebase(branch_name=AGREEING_BRANCH)
        assert await _stored_color_label(db, GAUGE_KIND, branch_name=AGREEING_BRANCH) == LABEL_OF_THE_DEFAULT_BRANCH
        assert await client.branch.merge(branch_name=AGREEING_BRANCH)

        merge = await read_merge_application(client=client, db=db, source_branch=AGREEING_BRANCH)
        assert merge.status == "APPLIED"
        assert merge.steps == [
            MergeStep(
                direction="BRANCH_ON_DEFAULT",
                status="APPLIED",
                schema_change="main:00009_testinggauge_color_update",
                operations=["ELEMENT_PROPERTY TestingGauge.color.label"],
            ),
            MergeStep(
                direction="BRANCH_ON_DEFAULT",
                status="APPLIED",
                schema_change="main:00010_testinggauge_color_update",
                operations=["ELEMENT_PROPERTY TestingGauge.color.label"],
            ),
        ]
        assert (
            await _stored_color_label(db, GAUGE_KIND, branch_name=registry.default_branch)
            == LABEL_OF_THE_DEFAULT_BRANCH
        )
        assert await stored_branch_status(db, AGREEING_BRANCH) is BranchStatus.MERGED
        await verify_graph(db=db)
