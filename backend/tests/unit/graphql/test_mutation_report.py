from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest
from graphql import FieldNode, FragmentDefinitionNode, OperationDefinitionNode, parse

from infrahub.core.changelog.models import NodeChangelog
from infrahub.core.constants import MutationAction
from infrahub.events.affected_nodes import AffectedNode
from infrahub.events.models import EventBranchContext, EventContext, EventMeta
from infrahub.events.node_action import NodeUpdatedEvent
from infrahub.graphql.field_extractor import extract_graphql_fields
from infrahub.graphql.mutations.report import (
    MutationReport,
    MutationReporter,
    RequestedNodeOutcome,
    SelectedReportFields,
    selected_report_fields,
)
from infrahub.graphql.types.mutation_report import (
    MUTATION_ACTION_TO_PAYLOAD,
    OUTCOME_TO_PAYLOAD,
    NodeMutationActionValue,
)
from tests.unit.graphql.helpers import AffectedNodesBuildCall, RecordingAffectedNodesSource

if TYPE_CHECKING:
    from infrahub.events import InfrahubEvent


@dataclass(frozen=True)
class _ResolveInfoStub:
    """The only two members the field extraction reads from the resolve info of a mutation field."""

    field_nodes: list[FieldNode]
    fragments: dict[str, FragmentDefinitionNode]


def _selected(mutation: str) -> SelectedReportFields:
    """Read the report fields that the first mutation field of the document selects."""
    document = parse(mutation)
    operation = next(node for node in document.definitions if isinstance(node, OperationDefinitionNode))
    fragments = {node.name.value: node for node in document.definitions if isinstance(node, FragmentDefinitionNode)}
    first_field = next(node for node in operation.selection_set.selections if isinstance(node, FieldNode))

    info = _ResolveInfoStub(field_nodes=[first_field], fragments=fragments)
    return selected_report_fields(fields=extract_graphql_fields(info=info))


@dataclass
class SelectionTestCase:
    name: str
    mutation: str
    expected: SelectedReportFields


SELECTION_TEST_CASES: list[SelectionTestCase] = [
    SelectionTestCase(
        name="only_ok_selects_neither_field",
        mutation='mutation { TestPersonCreate(data: {name: {value: "John"}}) { ok } }',
        expected=SelectedReportFields(action=False, affected_nodes=False),
    ),
    SelectionTestCase(
        name="action_alone",
        mutation='mutation { TestPersonCreate(data: {name: {value: "John"}}) { ok action } }',
        expected=SelectedReportFields(action=True, affected_nodes=False),
    ),
    SelectionTestCase(
        name="affected_nodes_alone",
        mutation='mutation { TestPersonCreate(data: {name: {value: "John"}}) { ok affected_nodes { id } } }',
        expected=SelectedReportFields(action=False, affected_nodes=True),
    ),
    SelectionTestCase(
        name="both_fields",
        mutation='mutation { TestPersonCreate(data: {name: {value: "John"}}) { action affected_nodes { id } } }',
        expected=SelectedReportFields(action=True, affected_nodes=True),
    ),
    SelectionTestCase(
        name="action_under_an_alias",
        mutation='mutation { TestPersonCreate(data: {name: {value: "John"}}) { ok outcome: action } }',
        expected=SelectedReportFields(action=True, affected_nodes=False),
    ),
    SelectionTestCase(
        name="affected_nodes_inside_an_inline_fragment",
        mutation="""
            mutation {
              TestPersonCreate(data: {name: {value: "John"}}) {
                ok
                ... on TestPersonCreate { affected_nodes { id } }
              }
            }
        """,
        expected=SelectedReportFields(action=False, affected_nodes=True),
    ),
    SelectionTestCase(
        name="affected_nodes_inside_a_named_fragment",
        mutation="""
            mutation {
              TestPersonCreate(data: {name: {value: "John"}}) {
                ok
                ...Report
              }
            }

            fragment Report on TestPersonCreate {
              affected_nodes { id }
            }
        """,
        expected=SelectedReportFields(action=False, affected_nodes=True),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in SELECTION_TEST_CASES])
def test_selected_report_fields(test_case: SelectionTestCase) -> None:
    assert _selected(mutation=test_case.mutation) == test_case.expected


PERSON_ID = "18a9c1e2-0000-4000-8000-000000000001"
PERSON_CHANGELOG = NodeChangelog(node_id=PERSON_ID, node_kind="TestPerson", display_label="John", hfid=["John"])
UPDATED_PERSON = NodeUpdatedEvent(
    meta=EventMeta(context=EventContext(branch=EventBranchContext(name="main"), account_id="account")),
    kind="TestPerson",
    node_id=PERSON_ID,
    changelog=PERSON_CHANGELOG,
)
KNOWN_CHANGELOG = NodeChangelog(
    node_id="18a9c1e2-0000-4000-8000-000000000002", node_kind="CoreStandardGroup", display_label="staff", hfid=None
)
SOURCE_RESULT = [
    AffectedNode(id=PERSON_ID, kind="TestPerson", action=MutationAction.UPDATED, display_label="John", hfid=("John",))
]
REPORTED_NODES = tuple(SOURCE_RESULT)


@dataclass
class ReportTestCase:
    name: str
    selected: SelectedReportFields
    outcome: RequestedNodeOutcome | None
    events: list[InfrahubEvent] | None
    expected: MutationReport
    expected_calls: list[AffectedNodesBuildCall]
    known_changelogs: list[NodeChangelog] = field(default_factory=list)


REPORT_TEST_CASES: list[ReportTestCase] = [
    ReportTestCase(
        name="neither_field_selected_reports_nothing_and_builds_nothing",
        selected=SelectedReportFields(action=False, affected_nodes=False),
        outcome=RequestedNodeOutcome.UPDATED,
        events=[UPDATED_PERSON],
        expected=MutationReport(action=None, affected_nodes=None),
        expected_calls=[],
    ),
    ReportTestCase(
        name="only_action_selected_reports_the_outcome_and_builds_nothing",
        selected=SelectedReportFields(action=True, affected_nodes=False),
        outcome=RequestedNodeOutcome.UNCHANGED,
        events=[UPDATED_PERSON],
        expected=MutationReport(action=RequestedNodeOutcome.UNCHANGED, affected_nodes=None),
        expected_calls=[],
    ),
    ReportTestCase(
        name="only_affected_nodes_selected_builds_from_the_events_and_known_changelogs",
        selected=SelectedReportFields(action=False, affected_nodes=True),
        outcome=RequestedNodeOutcome.UPDATED,
        events=[UPDATED_PERSON],
        known_changelogs=[KNOWN_CHANGELOG],
        expected=MutationReport(action=None, affected_nodes=REPORTED_NODES),
        expected_calls=[AffectedNodesBuildCall(events=[UPDATED_PERSON], known_changelogs=[KNOWN_CHANGELOG])],
    ),
    ReportTestCase(
        name="both_fields_selected",
        selected=SelectedReportFields(action=True, affected_nodes=True),
        outcome=RequestedNodeOutcome.CREATED,
        events=[UPDATED_PERSON],
        expected=MutationReport(action=RequestedNodeOutcome.CREATED, affected_nodes=REPORTED_NODES),
        expected_calls=[AffectedNodesBuildCall(events=[UPDATED_PERSON], known_changelogs=[])],
    ),
    ReportTestCase(
        name="affected_nodes_selected_without_built_events_gives_an_empty_list",
        selected=SelectedReportFields(action=False, affected_nodes=True),
        outcome=RequestedNodeOutcome.UPDATED,
        events=None,
        expected=MutationReport(action=None, affected_nodes=()),
        expected_calls=[],
    ),
    ReportTestCase(
        name="delete_with_both_fields_selected_reports_no_action",
        selected=SelectedReportFields(action=True, affected_nodes=True),
        outcome=None,
        events=[UPDATED_PERSON],
        expected=MutationReport(action=None, affected_nodes=REPORTED_NODES),
        expected_calls=[AffectedNodesBuildCall(events=[UPDATED_PERSON], known_changelogs=[])],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REPORT_TEST_CASES])
def test_report(test_case: ReportTestCase) -> None:
    source = RecordingAffectedNodesSource(affected_nodes=SOURCE_RESULT)
    reporter = MutationReporter(affected_nodes_source=source)

    report = reporter.report(
        selected=test_case.selected,
        outcome=test_case.outcome,
        events=test_case.events,
        known_changelogs=test_case.known_changelogs,
    )

    assert report == test_case.expected
    assert source.calls == test_case.expected_calls


def test_mutation_action_mapping_covers_every_action_an_affected_node_holds() -> None:
    assert set(MUTATION_ACTION_TO_PAYLOAD) == set(MutationAction) - {MutationAction.UNDEFINED}


def test_outcome_mapping_covers_every_outcome() -> None:
    assert set(OUTCOME_TO_PAYLOAD) == set(RequestedNodeOutcome)


def test_mappings_together_cover_every_payload_value() -> None:
    assert set(MUTATION_ACTION_TO_PAYLOAD.values()) | set(OUTCOME_TO_PAYLOAD.values()) == set(NodeMutationActionValue)
