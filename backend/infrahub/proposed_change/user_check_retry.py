"""Choose the members that a scoped run of one check definition runs, from the stored results of its validator."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.regeneration.models import MemberDecision, MemberRunReason
from infrahub.exceptions import ValidationError
from infrahub.proposed_change.constants import UNRESOLVED_CHECK_CONCLUSIONS

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.checks.instances import CheckInstanceSet
    from infrahub.core.regeneration.models import MemberSelection

REQUESTED_DETAIL = "a user asked to run it again"
FAILED_RESULT_DETAIL = "its last result failed or did not finish"


@dataclass(frozen=True, kw_only=True)
class UserCheckResultState:
    """A result of a user validator, as the planner reads it."""

    result_id: str
    check_instance_id: str | None
    conclusion: str | None

    @property
    def is_unresolved(self) -> bool:
        return self.conclusion in UNRESOLVED_CHECK_CONCLUSIONS


@dataclass(frozen=True, kw_only=True)
class UserCheckRunPlan:
    decisions: list[MemberDecision]
    """The members to run, in the order of the target group."""

    keeps_failure: bool
    """An unresolved result remains that this run neither updates nor deletes."""


class UserCheckRunPlanner:
    """Choose the members of a scoped run of one check definition.

    A result belongs to a member through its check instance, never through its name. ``member_ids`` holds the current
    members; for a global check it holds the check definition ID, the member ID that the member planner gives it.
    """

    def __init__(
        self,
        *,
        definition_name: str,
        targeted: bool,
        member_ids: Sequence[str],
        instances: CheckInstanceSet,
        results: Sequence[UserCheckResultState],
    ) -> None:
        self.definition_name = definition_name
        self._member_ids = list(member_ids)
        self._instance_ids_by_member: dict[str, str] = {}
        for member_id in self._member_ids:
            instance_id = instances.instance_id(member_id if targeted else None)
            if instance_id is not None:
                self._instance_ids_by_member[member_id] = instance_id
        self._members_by_instance_id = {
            instance_id: member_id for member_id, instance_id in self._instance_ids_by_member.items()
        }
        self._results = list(results)

    def plan_selected(self, *, selection: MemberSelection) -> UserCheckRunPlan:
        """Plan a run of the members that the branch selects, as a full run would.

        Raises:
            ValidationError: when the branch selects no member of the check definition.

        """
        decisions = [decision for decision in selection.decisions if decision.runs]
        if not decisions:
            raise ValidationError(
                f"No member of {self.definition_name} runs for the current changes of the branch. "
                "Run the user checks to refresh them."
            )
        return self._plan(decisions=decisions)

    def plan_requested(self, *, requested: Sequence[UserCheckResultState], failed_only: bool) -> UserCheckRunPlan:
        """Plan a run of the members of the requested results, or of the unresolved ones among them.

        Raises:
            ValidationError: when a requested result matches no current member, or when none of them is unresolved
                and only unresolved ones run.

        """
        for result in requested:
            if self._member_of(result) is None:
                raise ValidationError(
                    f"The result {result.result_id} matches no current member of {self.definition_name}. "
                    "Refresh the checks view."
                )
        selected = [result for result in requested if result.is_unresolved] if failed_only else list(requested)
        if not selected:
            raise self._no_failed_result()
        return self._plan(decisions=self._decisions_of(results=selected, failed_only=failed_only))

    def plan_failed(self) -> UserCheckRunPlan:
        """Plan a run of the members whose result failed or did not finish.

        Raises:
            ValidationError: when no result is unresolved, or when no unresolved result matches a current member.

        """
        unresolved = [result for result in self._results if result.is_unresolved]
        if not unresolved:
            raise self._no_failed_result()
        decisions = self._decisions_of(results=unresolved, failed_only=True)
        if not decisions:
            raise ValidationError(
                f"No failed user check of {self.definition_name} matches a current member. Run the user checks again."
            )
        return self._plan(decisions=decisions)

    def _no_failed_result(self) -> ValidationError:
        return ValidationError(f"No failed user check was found for {self.definition_name}. Run the user checks again.")

    def _member_of(self, result: UserCheckResultState) -> str | None:
        """Return the member ID of the result, or None when its instance belongs to no current member."""
        if result.check_instance_id is None:
            return None
        return self._members_by_instance_id.get(result.check_instance_id)

    def _decisions_of(self, *, results: Sequence[UserCheckResultState], failed_only: bool) -> list[MemberDecision]:
        detail = FAILED_RESULT_DETAIL if failed_only else REQUESTED_DETAIL
        member_ids = {member_id for result in results if (member_id := self._member_of(result)) is not None}
        return [
            MemberDecision(member_id=member_id, runs=True, reason=MemberRunReason.REQUESTED, detail=detail)
            for member_id in self._member_ids
            if member_id in member_ids
        ]

    def _plan(self, *, decisions: list[MemberDecision]) -> UserCheckRunPlan:
        running_instance_ids = {
            self._instance_ids_by_member[decision.member_id]
            for decision in decisions
            if decision.member_id in self._instance_ids_by_member
        }
        keeps_failure = any(
            result.is_unresolved and result.check_instance_id not in running_instance_ids for result in self._results
        )
        return UserCheckRunPlan(decisions=decisions, keeps_failure=keeps_failure)
