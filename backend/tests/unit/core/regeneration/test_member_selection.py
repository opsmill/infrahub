from __future__ import annotations

from dataclasses import dataclass, field

import pytest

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
    Widening,
    WideningReason,
)
from infrahub.graphql.analyzer import GraphQLQueryReport
from tests.helpers.diff_summary import node_diff

from .helpers import ImpactResolverCall, RecordingImpactResolver

BRANCH = "test-member-selection"
SUBSCRIBER_KIND = "CoreArtifact"
MEMBER_IDS = ["member-1", "member-2", "member-3"]
SUBSCRIBERS_BY_MEMBER = {"member-1": "subscriber-1", "member-2": "subscriber-2"}
SUBSCRIBED_IDS = {"subscriber-1", "subscriber-2"}
NON_UNIQUE_WIDENING = Widening(reason=WideningReason.NON_UNIQUE_TARGETS)
MODIFIED_KINDS_SELECTION = DefinitionSelection(flags=DefinitionSelect.MODIFIED_KINDS, reasons=[])
QUERY_CHANGED_SELECTION = DefinitionSelection(flags=DefinitionSelect.QUERY_CHANGED, reasons=[])


def _decision(member_id: str, reason: MemberRunReason, detail: str) -> MemberDecision:
    return MemberDecision(
        member_id=member_id, runs=reason is not MemberRunReason.NOT_IMPACTED, reason=reason, detail=detail
    )


@dataclass(frozen=True, kw_only=True)
class MemberSelectionCase:
    name: str
    definition_selection: DefinitionSelection = MODIFIED_KINDS_SELECTION
    impacted: list[str] = field(default_factory=list)
    widening: Widening | None = None
    subscribed_ids: set[str] = field(default_factory=lambda: set(SUBSCRIBED_IDS))
    added_member_ids: set[str] = field(default_factory=set)
    expected: MemberSelection
    expected_counts: dict[MemberRunReason, int]
    expected_selected_ids: list[str]


MEMBER_SELECTION_CASES = [
    MemberSelectionCase(
        name="every_member_when_the_query_changed",
        definition_selection=QUERY_CHANGED_SELECTION,
        expected=MemberSelection(
            decisions=[
                _decision("member-1", MemberRunReason.EVERY_MEMBER, EVERY_MEMBER_DETAIL),
                _decision("member-2", MemberRunReason.EVERY_MEMBER, EVERY_MEMBER_DETAIL),
                _decision("member-3", MemberRunReason.NO_CHECK_INSTANCE, NO_CHECK_INSTANCE_DETAIL),
            ],
        ),
        expected_counts={MemberRunReason.EVERY_MEMBER: 2, MemberRunReason.NO_CHECK_INSTANCE: 1},
        expected_selected_ids=["member-1", "member-2", "member-3"],
    ),
    MemberSelectionCase(
        name="impacted_members_only",
        impacted=["subscriber-1", "subscriber-of-another-definition"],
        expected=MemberSelection(
            decisions=[
                _decision("member-1", MemberRunReason.IMPACTED, IMPACTED_DETAIL),
                _decision("member-2", MemberRunReason.NOT_IMPACTED, NOT_IMPACTED_DETAIL),
                _decision("member-3", MemberRunReason.NO_CHECK_INSTANCE, NO_CHECK_INSTANCE_DETAIL),
            ],
            impacted_subscriber_ids=frozenset({"subscriber-1", "subscriber-of-another-definition"}),
        ),
        expected_counts={
            MemberRunReason.IMPACTED: 1,
            MemberRunReason.NOT_IMPACTED: 1,
            MemberRunReason.NO_CHECK_INSTANCE: 1,
        },
        expected_selected_ids=["member-1", "member-3"],
    ),
    MemberSelectionCase(
        name="widening_runs_every_member",
        widening=NON_UNIQUE_WIDENING,
        expected=MemberSelection(
            decisions=[
                _decision("member-1", MemberRunReason.EVERY_MEMBER, "the query does not guarantee unique targets"),
                _decision("member-2", MemberRunReason.EVERY_MEMBER, "the query does not guarantee unique targets"),
                _decision("member-3", MemberRunReason.NO_CHECK_INSTANCE, NO_CHECK_INSTANCE_DETAIL),
            ],
            widening=NON_UNIQUE_WIDENING,
            impacted_subscriber_ids=frozenset({"subscriber-1", "subscriber-2"}),
        ),
        expected_counts={MemberRunReason.EVERY_MEMBER: 2, MemberRunReason.NO_CHECK_INSTANCE: 1},
        expected_selected_ids=["member-1", "member-2", "member-3"],
    ),
    MemberSelectionCase(
        name="members_without_a_subscriber_run_when_nothing_is_impacted",
        expected=MemberSelection(
            decisions=[
                _decision("member-1", MemberRunReason.NOT_IMPACTED, NOT_IMPACTED_DETAIL),
                _decision("member-2", MemberRunReason.NOT_IMPACTED, NOT_IMPACTED_DETAIL),
                _decision("member-3", MemberRunReason.NO_CHECK_INSTANCE, NO_CHECK_INSTANCE_DETAIL),
            ],
        ),
        expected_counts={MemberRunReason.NOT_IMPACTED: 2, MemberRunReason.NO_CHECK_INSTANCE: 1},
        expected_selected_ids=["member-3"],
    ),
    MemberSelectionCase(
        name="subscriber_outside_subscribed_ids_runs",
        subscribed_ids={"subscriber-1"},
        expected=MemberSelection(
            decisions=[
                _decision("member-1", MemberRunReason.NOT_IMPACTED, NOT_IMPACTED_DETAIL),
                _decision("member-2", MemberRunReason.NO_SUBSCRIPTION, NO_SUBSCRIPTION_DETAIL),
                _decision("member-3", MemberRunReason.NO_CHECK_INSTANCE, NO_CHECK_INSTANCE_DETAIL),
            ],
        ),
        expected_counts={
            MemberRunReason.NOT_IMPACTED: 1,
            MemberRunReason.NO_SUBSCRIPTION: 1,
            MemberRunReason.NO_CHECK_INSTANCE: 1,
        },
        expected_selected_ids=["member-2", "member-3"],
    ),
    MemberSelectionCase(
        name="member_added_to_the_target_group_is_impacted",
        added_member_ids={"member-2", "member-3"},
        expected=MemberSelection(
            decisions=[
                _decision("member-1", MemberRunReason.NOT_IMPACTED, NOT_IMPACTED_DETAIL),
                _decision("member-2", MemberRunReason.IMPACTED, ADDED_TO_TARGET_GROUP_DETAIL),
                _decision("member-3", MemberRunReason.NO_CHECK_INSTANCE, NO_CHECK_INSTANCE_DETAIL),
            ],
        ),
        expected_counts={
            MemberRunReason.NOT_IMPACTED: 1,
            MemberRunReason.IMPACTED: 1,
            MemberRunReason.NO_CHECK_INSTANCE: 1,
        },
        expected_selected_ids=["member-2", "member-3"],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in MEMBER_SELECTION_CASES])
async def test_select_decides_each_member(case: MemberSelectionCase) -> None:
    resolver = RecordingImpactResolver(impacted=case.impacted, widening=case.widening)
    diff_summary = [node_diff(node_id="node-1", kind="TestDevice", branch=BRANCH, field_names=["name"])]
    query_report = GraphQLQueryReport(queries=[])

    selection = await MemberSelector(impact_resolver=resolver).select(
        definition_selection=case.definition_selection,
        diff_summary=diff_summary,
        query_branch=BRANCH,
        subscriber_kind=SUBSCRIBER_KIND,
        query_report=query_report,
        subscriber_ids_by_member=SUBSCRIBERS_BY_MEMBER,
        subscribed_ids=case.subscribed_ids,
        member_ids=MEMBER_IDS,
        added_member_ids=case.added_member_ids,
    )

    assert selection == case.expected
    assert selection.counts_by_reason() == case.expected_counts
    assert selection.selected_ids() == case.expected_selected_ids
    assert resolver.calls == [
        ImpactResolverCall(
            query_report=query_report,
            diff_summary=tuple(diff_summary),
            query_branch=BRANCH,
            subscriber_kind=SUBSCRIBER_KIND,
            every_target=("subscriber-1", "subscriber-2"),
        )
    ]
