"""Choose the members that a scoped run of one check definition runs, from the stored results of its validator."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.regeneration.models import MemberDecision, MemberRunReason
from infrahub.exceptions import ValidationError
from infrahub.proposed_change.constants import UNRESOLVED_CHECK_CONCLUSIONS

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from infrahub.checks.instances import CheckInstanceSet
    from infrahub.core.regeneration.models import MemberSelection

REQUESTED_DETAIL = "a user asked to run it again"
FAILED_RESULT_DETAIL = "its last result failed or did not finish"


@dataclass(frozen=True, kw_only=True)
class UserCheckResultState:
    """A result of a user validator, with the conclusion and the check instance that the planning reads."""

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

    covers_every_member: bool
    """The run covers the members that a full run would run, as a run of the validator does."""


class UserCheckRunPlanner:
    """Choose the members of a scoped run of one check definition.

    A result belongs to a member through its check instance, never through its name. ``member_ids`` holds the current
    members; for a global check it holds the check definition ID as its one member.
    """

    def __init__(
        self,
        *,
        definition_name: str,
        targeted: bool,
        member_ids: Sequence[str],
        instances: CheckInstanceSet,
        results: Sequence[UserCheckResultState],
        validator_failed: bool,
    ) -> None:
        self.definition_name = definition_name
        self._validator_failed = validator_failed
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
        # A member check updates the result with the lowest ID of its instance and leaves any other one as it is.
        self._first_result_ids: dict[str, str] = {}
        for result in sorted(self._results, key=lambda result: result.result_id):
            if result.check_instance_id is not None:
                self._first_result_ids.setdefault(result.check_instance_id, result.result_id)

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
        return UserCheckRunPlan(decisions=decisions, covers_every_member=True)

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
        return UserCheckRunPlan(
            decisions=self._decisions_of(results=selected, failed_only=failed_only), covers_every_member=False
        )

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
        return UserCheckRunPlan(decisions=decisions, covers_every_member=False)

    def keeps_failure(self, *, plan: UserCheckRunPlan, running_instance_ids: Collection[str]) -> bool:
        """Tell whether the validator stays failed after the run, given the check instances that really run.

        A planned member can drop out before its check starts, so the answer cannot come from the plan alone.
        A validator that failed with no unresolved result, as when a member check raised, can only recover from a run
        that covers every member.
        """
        unresolved = [result for result in self._results if result.is_unresolved]
        updated_result_ids = {
            self._first_result_ids[instance_id]
            for instance_id in running_instance_ids
            if instance_id in self._first_result_ids
        }
        if any(result.result_id not in updated_result_ids for result in unresolved):
            return True
        return self._validator_failed and not unresolved and not plan.covers_every_member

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
