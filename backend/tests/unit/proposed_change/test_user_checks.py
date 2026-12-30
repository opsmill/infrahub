from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from infrahub.checks.instances import CheckInstanceSet, StoredCheckInstance
from infrahub.checks.models import CheckDefinitionModel, QuerylessCheckDefinition
from infrahub.core.regeneration.member_selection import (
    ADDED_TO_TARGET_GROUP_DETAIL,
    EVERY_MEMBER_DETAIL,
    IMPACTED_DETAIL,
    NO_CHECK_INSTANCE_DETAIL,
    NO_SUBSCRIPTION_DETAIL,
    NOT_IMPACTED_DETAIL,
    MemberSelector,
)
from infrahub.core.regeneration.models import (
    DefinitionSelect,
    DefinitionSelection,
    MemberDecision,
    MemberRunReason,
    MemberSelection,
    RegenerationDefinition,
    RegenerationReason,
    RegenerationTrigger,
)
from infrahub.graphql.analyzer import GraphQLQueryReport
from infrahub.proposed_change.user_checks import (
    NO_FINGERPRINT_DETAIL,
    NO_QUERY_DETAIL,
    NOT_SELECTED_DETAIL,
    CheckDefinitionState,
    ProposedChangeCheckDefinitionModel,
    ResultDeletion,
    SelectedCheckDefinition,
    StoredResult,
    UserCheckMemberPlanner,
    UserCheckPipelinePlan,
    UserCheckPipelineSelector,
    ValidatorDeletion,
    definition_state_triggers,
    describe_member_decisions,
    groups_with_member_changes,
    select_result_deletions,
)
from tests.helpers.diff_summary import node_diff
from tests.unit.core.regeneration.helpers import RecordingImpactResolver

BRANCH = "user-checks"
NOT_SELECTED = DefinitionSelection(flags=DefinitionSelect.NONE, reasons=[])
MODIFIED_KINDS = DefinitionSelection(flags=DefinitionSelect.MODIFIED_KINDS, reasons=[])
QUERY_CHANGED_TRIGGER = RegenerationTrigger(code=RegenerationReason.QUERY_CHANGED, detail="query changed")
QUERY_CHANGED = DefinitionSelection(flags=DefinitionSelect.QUERY_CHANGED, reasons=[QUERY_CHANGED_TRIGGER])


def _definition(
    definition_id: str = "definition-1", group_id: str | None = "group-1", fingerprint: str | None = "fingerprint"
) -> CheckDefinitionModel:
    return CheckDefinitionModel(
        definition_id=definition_id,
        definition_name=f"name-{definition_id}",
        query_id="query-1",
        query_name="query",
        query_payload="query { TestDevice { edges { node { id } } } }",
        repository_id="repository-1",
        group_id=group_id,
        file_path="checks/check.py",
        class_name="Check",
        timeout=10,
        fingerprint=fingerprint,
    )


def _queryless(definition_id: str = "definition-q", group_id: str | None = "group-1") -> QuerylessCheckDefinition:
    return QuerylessCheckDefinition(
        definition_id=definition_id,
        definition_name=f"name-{definition_id}",
        repository_id="repository-1",
        group_id=group_id,
    )


def _instance(member_id: str | None, subscribed: bool = True) -> StoredCheckInstance:
    return StoredCheckInstance(
        instance_id=f"instance-{member_id}",
        definition_id="definition-1",
        member_id=member_id,
        subscribed=subscribed,
        updated_at=None,
    )


def _instances(*instances: StoredCheckInstance) -> CheckInstanceSet:
    return CheckInstanceSet(kept={instance.member_id: instance for instance in instances})


def _decision(member_id: str, reason: MemberRunReason, detail: str) -> MemberDecision:
    return MemberDecision(
        member_id=member_id, runs=reason is not MemberRunReason.NOT_IMPACTED, reason=reason, detail=detail
    )


@dataclass
class FixedDefinitionSelector:
    selection: DefinitionSelection
    calls: list[str] = field(default_factory=list)

    def select(self, *, definition: RegenerationDefinition, query_kinds: set[str]) -> DefinitionSelection:
        self.calls.append(definition.definition_id)
        return self.selection


class EmptyQueryAnalyzer:
    def analyze(self, *, query_payload: str, query_branch: str) -> GraphQLQueryReport:
        return GraphQLQueryReport(queries=[])


@dataclass(frozen=True, kw_only=True)
class ResultDeletionCase:
    name: str
    results: list[StoredResult]
    running_ids: list[str]
    current_instance_ids: set[str] = field(default_factory=set)
    expected: list[ResultDeletion]


RESULT_DELETION_CASES = [
    ResultDeletionCase(
        name="results_of_running_checks_are_kept",
        results=[StoredResult(result_id="r1", name="a", check_instance_id="i-a")],
        running_ids=["i-a"],
        expected=[],
    ),
    ResultDeletionCase(
        name="results_of_unselected_and_departed_members_are_deleted",
        results=[
            StoredResult(result_id="r1", name="a", check_instance_id="i-a"),
            StoredResult(result_id="r2", name="b", check_instance_id="i-b"),
        ],
        running_ids=[],
        current_instance_ids={"i-a"},
        expected=[
            ResultDeletion(result_id="r1", name="a", reason="its member was not selected"),
            ResultDeletion(result_id="r2", name="b", reason="its member is no longer in the target group"),
        ],
    ),
    ResultDeletionCase(
        name="result_without_instance_is_deleted",
        results=[
            StoredResult(result_id="r1", name="a", check_instance_id=None),
            StoredResult(result_id="r2", name="a", check_instance_id="i-a"),
        ],
        running_ids=["i-a"],
        expected=[ResultDeletion(result_id="r1", name="a", reason="it has no check instance")],
    ),
    ResultDeletionCase(
        name="second_result_of_the_same_instance_is_deleted",
        results=[
            StoredResult(result_id="r1", name="a", check_instance_id="i-a"),
            StoredResult(result_id="r2", name="a", check_instance_id="i-a"),
        ],
        running_ids=["i-a"],
        expected=[ResultDeletion(result_id="r2", name="a", reason="its check already has a result")],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in RESULT_DELETION_CASES])
def test_select_result_deletions(case: ResultDeletionCase) -> None:
    assert (
        select_result_deletions(
            results=case.results, running_ids=case.running_ids, current_instance_ids=case.current_instance_ids
        )
        == case.expected
    )


@dataclass(frozen=True, kw_only=True)
class DescribeCase:
    name: str
    decisions: list[MemberDecision]
    expected: str


DESCRIBE_CASES = [
    DescribeCase(
        name="one_impacted_member",
        decisions=[
            _decision("m1", MemberRunReason.IMPACTED, IMPACTED_DETAIL),
            _decision("m2", MemberRunReason.NOT_IMPACTED, NOT_IMPACTED_DETAIL),
            _decision("m3", MemberRunReason.NOT_IMPACTED, NOT_IMPACTED_DETAIL),
        ],
        expected="1 member ran: impacted by the change. 2 did not run: not impacted",
    ),
    DescribeCase(
        name="several_reasons",
        decisions=[
            _decision("m1", MemberRunReason.IMPACTED, IMPACTED_DETAIL),
            _decision("m2", MemberRunReason.NO_CHECK_INSTANCE, NO_CHECK_INSTANCE_DETAIL),
            _decision("m3", MemberRunReason.NO_CHECK_INSTANCE, NO_CHECK_INSTANCE_DETAIL),
        ],
        expected="3 members ran: 1 impacted by the change, 2 without a check instance",
    ),
    DescribeCase(
        name="nothing_runs",
        decisions=[_decision("m1", MemberRunReason.NOT_IMPACTED, NOT_IMPACTED_DETAIL)],
        expected="0 members ran. 1 did not run: not impacted",
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in DESCRIBE_CASES])
def test_describe_member_decisions(case: DescribeCase) -> None:
    assert describe_member_decisions(case.decisions) == case.expected


@dataclass(frozen=True, kw_only=True)
class TriggerCase:
    name: str
    definition: ProposedChangeCheckDefinitionModel
    state: CheckDefinitionState
    expected_codes: list[RegenerationReason]


TRIGGER_CASES = [
    TriggerCase(
        name="nothing_forces_a_run",
        definition=_definition(),
        state=CheckDefinitionState(member_ids=["m1"], instances=_instances(_instance("m1"))),
        expected_codes=[],
    ),
    TriggerCase(
        name="every_member_state_trigger",
        definition=_definition(fingerprint=None),
        state=CheckDefinitionState(
            member_ids=["m1", "m2", "m3"],
            instances=_instances(_instance("m1"), _instance("m2", subscribed=False)),
            added_member_ids=frozenset({"m1"}),
        ),
        expected_codes=[
            RegenerationReason.DEFINITION_MISSING_FINGERPRINT,
            RegenerationReason.MEMBERS_WITHOUT_CHECK_INSTANCE,
            RegenerationReason.MEMBERS_WITHOUT_SUBSCRIPTION,
            RegenerationReason.MEMBERS_ADDED_TO_TARGET_GROUP,
        ],
    ),
    TriggerCase(
        name="global_check_without_instance",
        definition=_definition(group_id=None),
        state=CheckDefinitionState(member_ids=[], instances=_instances()),
        expected_codes=[RegenerationReason.MEMBERS_WITHOUT_CHECK_INSTANCE],
    ),
    TriggerCase(
        name="global_check_ignores_the_subscription",
        definition=_definition(group_id=None),
        state=CheckDefinitionState(member_ids=[], instances=_instances(_instance(None, subscribed=False))),
        expected_codes=[],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in TRIGGER_CASES])
def test_definition_state_triggers(case: TriggerCase) -> None:
    triggers = definition_state_triggers(definition=case.definition, state=case.state)
    assert [trigger.code for trigger in triggers] == case.expected_codes


@dataclass(frozen=True, kw_only=True)
class TriggerDetailCase:
    name: str
    member_ids: list[str]
    instances: CheckInstanceSet
    expected_details: list[str]


TRIGGER_DETAIL_CASES = [
    TriggerDetailCase(
        name="one_member",
        member_ids=["m1", "m2"],
        instances=_instances(_instance("m1", subscribed=False)),
        expected_details=[
            "1 member of name-definition-1 has no check instance on this branch",
            "1 member of name-definition-1 has a check instance without a subscription",
        ],
    ),
    TriggerDetailCase(
        name="several_members",
        member_ids=["m1", "m2", "m3", "m4"],
        instances=_instances(_instance("m1", subscribed=False), _instance("m2", subscribed=False)),
        expected_details=[
            "2 members of name-definition-1 have no check instance on this branch",
            "2 members of name-definition-1 have a check instance without a subscription",
        ],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in TRIGGER_DETAIL_CASES])
def test_definition_state_triggers_count_the_members(case: TriggerDetailCase) -> None:
    triggers = definition_state_triggers(
        definition=_definition(), state=CheckDefinitionState(member_ids=case.member_ids, instances=case.instances)
    )
    assert [trigger.detail for trigger in triggers] == case.expected_details


def test_pipeline_selector_runs_selected_definitions_and_deletes_the_validators_of_the_others() -> None:
    selected = _definition(definition_id="selected", fingerprint=None)
    unselected = _definition(definition_id="unselected")
    queryless = _queryless()
    state = CheckDefinitionState(member_ids=["m1"], instances=_instances(_instance("m1")))
    definition_selector = FixedDefinitionSelector(selection=NOT_SELECTED)

    plan = UserCheckPipelineSelector(
        definition_selector=definition_selector, query_analyzer=EmptyQueryAnalyzer(), branch=BRANCH
    ).select(
        definitions=[selected, unselected, queryless],
        states={"selected": state, "unselected": state, "definition-q": state},
        validator_ids_by_definition={"unselected": ["v-unselected"], "deleted": ["v-deleted"], "selected": ["v-1"]},
    )

    assert plan == UserCheckPipelinePlan(
        selected=[
            SelectedCheckDefinition(
                definition=selected,
                reasons=[
                    RegenerationTrigger(
                        code=RegenerationReason.DEFINITION_MISSING_FINGERPRINT,
                        detail="The check definition name-selected has no fingerprint, so every member runs",
                    )
                ],
            ),
            SelectedCheckDefinition(
                definition=queryless,
                reasons=[
                    RegenerationTrigger(
                        code=RegenerationReason.NO_QUERY,
                        detail="The check definition name-definition-q has no query, so every member runs",
                    )
                ],
            ),
        ],
        deletions=[
            ValidatorDeletion(
                check_definition_id="unselected", validator_id="v-unselected", reason=NOT_SELECTED_DETAIL
            ),
            ValidatorDeletion(
                check_definition_id="deleted",
                validator_id="v-deleted",
                reason="the check definition no longer exists on the branch",
            ),
        ],
        not_run=[f"The check definition name-unselected did not run: {NOT_SELECTED_DETAIL}"],
    )
    assert definition_selector.calls == ["selected", "unselected"]


def test_groups_with_member_changes() -> None:
    diff_summary = [
        node_diff(
            node_id="group-1", kind="CoreStandardGroup", field_names=["members"], element_type="RELATIONSHIP_MANY"
        ),
        node_diff(node_id="group-2", kind="CoreStandardGroup", field_names=["description"]),
        node_diff(
            node_id="group-3", kind="CoreStandardGroup", field_names=["members"], element_type="RELATIONSHIP_MANY"
        ),
    ]

    assert groups_with_member_changes(diff_summary=diff_summary, group_ids=["group-1", "group-2"]) == {"group-1"}


@dataclass(frozen=True, kw_only=True)
class PlannerCase:
    name: str
    definition: ProposedChangeCheckDefinitionModel
    instances: CheckInstanceSet
    selection: DefinitionSelection = NOT_SELECTED
    impacted: list[str] = field(default_factory=list)
    added_member_ids: set[str] = field(default_factory=set)
    expected: list[MemberDecision]


MEMBERS = ["m1", "m2"]
BOTH_INSTANCES = _instances(_instance("m1"), _instance("m2"))

PLANNER_CASES = [
    PlannerCase(
        name="queryless_runs_every_member",
        definition=_queryless(),
        instances=_instances(_instance("m1")),
        expected=[
            _decision("m1", MemberRunReason.EVERY_MEMBER, NO_QUERY_DETAIL),
            _decision("m2", MemberRunReason.NO_CHECK_INSTANCE, NO_CHECK_INSTANCE_DETAIL),
        ],
    ),
    PlannerCase(
        name="missing_fingerprint_runs_every_member",
        definition=_definition(fingerprint=None),
        instances=_instances(_instance("m1"), _instance("m2", subscribed=False)),
        expected=[
            _decision("m1", MemberRunReason.EVERY_MEMBER, NO_FINGERPRINT_DETAIL),
            _decision("m2", MemberRunReason.NO_SUBSCRIPTION, NO_SUBSCRIPTION_DETAIL),
        ],
    ),
    PlannerCase(
        name="impacted_and_added_members_run",
        definition=_definition(),
        instances=BOTH_INSTANCES,
        selection=MODIFIED_KINDS,
        impacted=["instance-m1"],
        added_member_ids={"m2"},
        expected=[
            _decision("m1", MemberRunReason.IMPACTED, IMPACTED_DETAIL),
            _decision("m2", MemberRunReason.IMPACTED, ADDED_TO_TARGET_GROUP_DETAIL),
        ],
    ),
    PlannerCase(
        name="unaffected_members_do_not_run",
        definition=_definition(),
        instances=BOTH_INSTANCES,
        expected=[
            _decision("m1", MemberRunReason.NOT_IMPACTED, NOT_IMPACTED_DETAIL),
            _decision("m2", MemberRunReason.NOT_IMPACTED, NOT_IMPACTED_DETAIL),
        ],
    ),
    PlannerCase(
        name="global_check_without_instance_runs",
        definition=_definition(group_id=None),
        instances=_instances(),
        expected=[_decision("definition-1", MemberRunReason.NO_CHECK_INSTANCE, NO_CHECK_INSTANCE_DETAIL)],
    ),
    PlannerCase(
        name="global_check_with_changed_query_runs",
        definition=_definition(group_id=None),
        instances=_instances(_instance(None)),
        selection=QUERY_CHANGED,
        expected=[_decision("definition-1", MemberRunReason.EVERY_MEMBER, EVERY_MEMBER_DETAIL)],
    ),
    PlannerCase(
        name="global_check_with_changed_kinds_runs",
        definition=_definition(group_id=None),
        instances=_instances(_instance(None)),
        selection=MODIFIED_KINDS,
        expected=[_decision("definition-1", MemberRunReason.IMPACTED, IMPACTED_DETAIL)],
    ),
    PlannerCase(
        name="global_check_not_selected_does_not_run",
        definition=_definition(group_id=None),
        instances=_instances(_instance(None)),
        expected=[_decision("definition-1", MemberRunReason.NOT_IMPACTED, NOT_IMPACTED_DETAIL)],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in PLANNER_CASES])
async def test_member_planner(case: PlannerCase) -> None:
    planner = UserCheckMemberPlanner(
        definition_selector=FixedDefinitionSelector(selection=case.selection),
        member_selector=MemberSelector(impact_resolver=RecordingImpactResolver(impacted=case.impacted)),
        query_analyzer=EmptyQueryAnalyzer(),
        diff_summary=[],
        branch=BRANCH,
    )

    selection = await planner.plan(
        definition=case.definition,
        member_ids=MEMBERS,
        instances=case.instances,
        added_member_ids=case.added_member_ids,
    )

    assert selection.decisions == case.expected
    assert isinstance(selection, MemberSelection)
