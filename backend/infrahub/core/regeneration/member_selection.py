from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from .members import member_run_reason
from .models import MemberDecision, MemberRunReason, MemberSelection

if TYPE_CHECKING:
    from collections.abc import Collection

    from infrahub_sdk.diff import NodeDiff

    from infrahub.graphql.analyzer import GraphQLQueryReport

    from .models import DefinitionSelection, TargetSelection, Widening

NO_CHECK_INSTANCE_DETAIL = "without a check instance"
NO_SUBSCRIPTION_DETAIL = "without a subscription"
IMPACTED_DETAIL = "impacted by the change"
ADDED_TO_TARGET_GROUP_DETAIL = "joined the target group on this branch"
EVERY_MEMBER_DETAIL = "the query, the definition or a file it depends on changed"
NOT_IMPACTED_DETAIL = "not impacted"

_DETAILS = {
    MemberRunReason.NO_CHECK_INSTANCE: NO_CHECK_INSTANCE_DETAIL,
    MemberRunReason.NO_SUBSCRIPTION: NO_SUBSCRIPTION_DETAIL,
    MemberRunReason.IMPACTED: IMPACTED_DETAIL,
    MemberRunReason.EVERY_MEMBER: EVERY_MEMBER_DETAIL,
    MemberRunReason.NOT_IMPACTED: NOT_IMPACTED_DETAIL,
}


class SubscriberImpactResolver(Protocol):
    async def resolve(
        self,
        *,
        query_report: GraphQLQueryReport,
        diff_summary: list[NodeDiff],
        query_branch: str,
        subscriber_kind: str,
        every_target: list[str],
    ) -> TargetSelection: ...


class MemberSelector:
    """Decide which members of one definition run for the changes of a branch, and why."""

    def __init__(self, *, impact_resolver: SubscriberImpactResolver) -> None:
        self._impact_resolver = impact_resolver

    async def select(
        self,
        *,
        definition_selection: DefinitionSelection,
        diff_summary: list[NodeDiff],
        query_branch: str,
        subscriber_kind: str,
        query_report: GraphQLQueryReport,
        subscriber_ids_by_member: dict[str, str],
        subscribed_ids: Collection[str],
        member_ids: list[str],
        added_member_ids: Collection[str],
    ) -> MemberSelection:
        target_selection = await self._impact_resolver.resolve(
            query_report=query_report,
            diff_summary=diff_summary,
            query_branch=query_branch,
            subscriber_kind=subscriber_kind,
            every_target=list(subscriber_ids_by_member.values()),
        )
        impacted_ids = frozenset(target_selection.ids)
        every_member = definition_selection.every_member or target_selection.widening is not None
        decisions = []
        for member_id in member_ids:
            subscriber_id = subscriber_ids_by_member.get(member_id)
            reason = member_run_reason(
                subscriber_id=subscriber_id,
                subscribed=subscriber_id in subscribed_ids,
                every_member=every_member,
                impacted_ids=impacted_ids,
            )
            detail = _detail(
                reason=reason, definition_selection=definition_selection, widening=target_selection.widening
            )
            if reason is MemberRunReason.NOT_IMPACTED and member_id in added_member_ids:
                reason = MemberRunReason.IMPACTED
                detail = ADDED_TO_TARGET_GROUP_DETAIL
            decisions.append(
                MemberDecision(
                    member_id=member_id, runs=reason is not MemberRunReason.NOT_IMPACTED, reason=reason, detail=detail
                )
            )
        return MemberSelection(
            decisions=decisions, widening=target_selection.widening, impacted_subscriber_ids=impacted_ids
        )


def _detail(*, reason: MemberRunReason, definition_selection: DefinitionSelection, widening: Widening | None) -> str:
    if reason is MemberRunReason.EVERY_MEMBER and widening is not None and not definition_selection.every_member:
        return widening.detail
    return _DETAILS[reason]
