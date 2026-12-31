from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.checks.instances import CheckInstanceSet, StoredCheckInstance
from infrahub.core.regeneration.models import MemberDecision, MemberRunReason, MemberSelection
from infrahub.exceptions import ValidationError
from infrahub.proposed_change.user_check_retry import (
    FAILED_RESULT_DETAIL,
    REQUESTED_DETAIL,
    UserCheckResultState,
    UserCheckRunPlan,
    UserCheckRunPlanner,
)

DEFINITION_ID = "definition-1"
DEFINITION_NAME = "check-tags"
MEMBER_IDS = ["tag-1", "tag-2", "tag-3", "tag-4"]
INSTANCE_IDS = {"tag-1": "instance-1", "tag-2": "instance-2", "tag-3": "instance-3"}


def _instance(member_id: str | None, instance_id: str) -> StoredCheckInstance:
    return StoredCheckInstance(
        instance_id=instance_id, definition_id=DEFINITION_ID, member_id=member_id, subscribed=True, updated_at=None
    )


INSTANCES = CheckInstanceSet(
    kept={
        **{member_id: _instance(member_id, instance_id) for member_id, instance_id in INSTANCE_IDS.items()},
        # The tag that left the target group keeps its instance until a run over every member deletes it.
        "tag-gone": _instance("tag-gone", "instance-gone"),
    }
)
FAILED = UserCheckResultState(result_id="result-1", check_instance_id="instance-1", conclusion="failure")
UNFINISHED = UserCheckResultState(result_id="result-2", check_instance_id="instance-2", conclusion="unknown")
PASSED = UserCheckResultState(result_id="result-3", check_instance_id="instance-3", conclusion="success")
FAILED_OF_LEFT_MEMBER = UserCheckResultState(
    result_id="result-gone", check_instance_id="instance-gone", conclusion="failure"
)
FAILED_WITHOUT_INSTANCE = UserCheckResultState(result_id="result-old", check_instance_id=None, conclusion="failure")
FAILED_AGAIN = UserCheckResultState(result_id="result-1b", check_instance_id="instance-1", conclusion="failure")


def _planner(*results: UserCheckResultState, validator_failed: bool = True) -> UserCheckRunPlanner:
    return UserCheckRunPlanner(
        definition_name=DEFINITION_NAME,
        targeted=True,
        member_ids=MEMBER_IDS,
        instances=INSTANCES,
        results=results,
        validator_failed=validator_failed,
    )


def _requested(member_id: str, detail: str = REQUESTED_DETAIL) -> MemberDecision:
    return MemberDecision(member_id=member_id, runs=True, reason=MemberRunReason.REQUESTED, detail=detail)


def _keeps_failure(planner: UserCheckRunPlanner, plan: UserCheckRunPlan) -> bool:
    """Tell whether the validator stays failed when every planned member runs."""
    running_instance_ids = {INSTANCE_IDS[decision.member_id] for decision in plan.decisions}
    return planner.keeps_failure(plan=plan, running_instance_ids=running_instance_ids)


@dataclass(frozen=True)
class PlanCase:
    name: str
    results: tuple[UserCheckResultState, ...]
    expected_decisions: list[MemberDecision]
    expected_keeps_failure: bool


FAILED_ONLY_CASES = [
    PlanCase(
        name="runs_the_members_of_failed_and_unfinished_results",
        results=(FAILED, UNFINISHED, PASSED),
        expected_decisions=[_requested("tag-1", FAILED_RESULT_DETAIL), _requested("tag-2", FAILED_RESULT_DETAIL)],
        expected_keeps_failure=False,
    ),
    PlanCase(
        name="keeps_the_validator_failed_for_a_failed_result_of_a_member_that_left_the_group",
        results=(FAILED, FAILED_OF_LEFT_MEMBER),
        expected_decisions=[_requested("tag-1", FAILED_RESULT_DETAIL)],
        expected_keeps_failure=True,
    ),
    PlanCase(
        name="keeps_the_validator_failed_for_a_failed_result_without_a_check_instance",
        results=(FAILED, FAILED_WITHOUT_INSTANCE),
        expected_decisions=[_requested("tag-1", FAILED_RESULT_DETAIL)],
        expected_keeps_failure=True,
    ),
    PlanCase(
        name="runs_a_member_once_and_keeps_the_validator_failed_for_its_second_failed_result",
        results=(FAILED, FAILED_AGAIN),
        expected_decisions=[_requested("tag-1", FAILED_RESULT_DETAIL)],
        expected_keeps_failure=True,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILED_ONLY_CASES])
def test_failed_retry_runs_the_members_of_unresolved_results(case: PlanCase) -> None:
    planner = _planner(*case.results)

    plan = planner.plan_failed()

    assert plan.decisions == case.expected_decisions
    assert _keeps_failure(planner, plan) is case.expected_keeps_failure


def test_failed_retry_refuses_when_no_result_is_unresolved() -> None:
    with pytest.raises(
        ValidationError, match=r"^No failed user check was found for check-tags\. Run the user checks again\.$"
    ):
        _planner(PASSED).plan_failed()


def test_failed_retry_refuses_when_no_unresolved_result_matches_a_current_member() -> None:
    with pytest.raises(
        ValidationError,
        match=r"^No failed user check of check-tags matches a current member\. Run the user checks again\.$",
    ):
        _planner(FAILED_OF_LEFT_MEMBER, FAILED_WITHOUT_INSTANCE).plan_failed()


def test_requested_results_run_their_members_and_keep_the_validator_failed_for_the_other_unresolved_results() -> None:
    planner = _planner(FAILED, UNFINISHED, PASSED)

    plan = planner.plan_requested(requested=[PASSED], failed_only=False)

    assert plan.decisions == [_requested("tag-3")]
    assert _keeps_failure(planner, plan) is True


def test_requested_results_that_cover_every_unresolved_result_leave_nothing_to_keep() -> None:
    planner = _planner(FAILED, UNFINISHED, PASSED)

    plan = planner.plan_requested(requested=[UNFINISHED, FAILED], failed_only=False)

    assert plan.decisions == [_requested("tag-1"), _requested("tag-2")]
    assert _keeps_failure(planner, plan) is False


def test_requested_results_with_failed_only_run_only_the_unresolved_ones() -> None:
    planner = _planner(FAILED, UNFINISHED, PASSED)

    plan = planner.plan_requested(requested=[FAILED, PASSED], failed_only=True)

    assert plan.decisions == [_requested("tag-1", FAILED_RESULT_DETAIL)]
    assert _keeps_failure(planner, plan) is True


def test_requested_results_with_failed_only_refuse_when_all_of_them_passed() -> None:
    with pytest.raises(
        ValidationError, match=r"^No failed user check was found for check-tags\. Run the user checks again\.$"
    ):
        _planner(FAILED, PASSED).plan_requested(requested=[PASSED], failed_only=True)


def test_a_requested_result_of_a_member_that_left_the_group_is_refused() -> None:
    with pytest.raises(
        ValidationError,
        match=r"^The result result-gone matches no current member of check-tags\. Refresh the checks view\.$",
    ):
        _planner(FAILED, FAILED_OF_LEFT_MEMBER).plan_requested(
            requested=[FAILED, FAILED_OF_LEFT_MEMBER], failed_only=False
        )


def test_a_requested_result_without_a_check_instance_is_refused() -> None:
    with pytest.raises(
        ValidationError,
        match=r"^The result result-old matches no current member of check-tags\. Refresh the checks view\.$",
    ):
        _planner(FAILED_WITHOUT_INSTANCE).plan_requested(requested=[FAILED_WITHOUT_INSTANCE], failed_only=False)


def test_a_planned_member_that_does_not_run_leaves_its_unresolved_result_to_keep_the_validator_failed() -> None:
    planner = _planner(FAILED, UNFINISHED)
    plan = planner.plan_failed()

    # The node of the member of the second result was deleted after the group was read, so its check does not start.
    assert planner.keeps_failure(plan=plan, running_instance_ids={"instance-1"}) is True
    assert planner.keeps_failure(plan=plan, running_instance_ids={"instance-1", "instance-2"}) is False


def test_a_validator_that_failed_without_an_unresolved_result_stays_failed_after_a_run_of_some_members() -> None:
    planner = _planner(PASSED, validator_failed=True)

    plan = planner.plan_requested(requested=[PASSED], failed_only=False)

    assert _keeps_failure(planner, plan) is True


def test_a_validator_that_passed_is_not_kept_failed_by_a_run_of_some_members() -> None:
    planner = _planner(PASSED, validator_failed=False)

    plan = planner.plan_requested(requested=[PASSED], failed_only=False)

    assert _keeps_failure(planner, plan) is False


def _selection(*run_member_ids: str) -> MemberSelection:
    return MemberSelection(
        decisions=[
            MemberDecision(
                member_id=member_id,
                runs=member_id in run_member_ids,
                reason=MemberRunReason.IMPACTED if member_id in run_member_ids else MemberRunReason.NOT_IMPACTED,
                detail="impacted by the change" if member_id in run_member_ids else "not impacted",
            )
            for member_id in MEMBER_IDS
        ]
    )


def test_a_selected_run_keeps_the_validator_failed_for_an_unresolved_result_of_a_member_it_does_not_run() -> None:
    planner = _planner(FAILED, UNFINISHED, PASSED)

    plan = planner.plan_selected(selection=_selection("tag-1", "tag-3"))

    assert plan.decisions == [
        MemberDecision(member_id="tag-1", runs=True, reason=MemberRunReason.IMPACTED, detail="impacted by the change"),
        MemberDecision(member_id="tag-3", runs=True, reason=MemberRunReason.IMPACTED, detail="impacted by the change"),
    ]
    assert _keeps_failure(planner, plan) is True


def test_a_selected_run_that_covers_every_unresolved_result_keeps_nothing() -> None:
    planner = _planner(FAILED, UNFINISHED, PASSED)

    plan = planner.plan_selected(selection=_selection("tag-1", "tag-2"))

    assert [decision.member_id for decision in plan.decisions] == ["tag-1", "tag-2"]
    assert _keeps_failure(planner, plan) is False


def test_a_selected_run_ends_a_failure_that_no_result_explains_because_it_covers_every_selected_member() -> None:
    planner = _planner(PASSED, validator_failed=True)

    plan = planner.plan_selected(selection=_selection("tag-1", "tag-3"))

    assert _keeps_failure(planner, plan) is False


def test_a_selected_run_without_a_member_to_run_is_refused() -> None:
    with pytest.raises(
        ValidationError,
        match=r"^No member of check-tags runs for the current changes of the branch\. Run the user checks to refresh them\.$",
    ):
        _planner(FAILED).plan_selected(selection=_selection())


def test_a_global_check_is_planned_through_the_instance_without_a_member() -> None:
    global_instances = CheckInstanceSet(kept={None: _instance(None, "instance-global")})
    result = UserCheckResultState(result_id="result-global", check_instance_id="instance-global", conclusion="failure")
    planner = UserCheckRunPlanner(
        definition_name=DEFINITION_NAME,
        targeted=False,
        member_ids=[DEFINITION_ID],
        instances=global_instances,
        results=[result],
        validator_failed=True,
    )

    plan = planner.plan_failed()

    assert plan.decisions == [_requested(DEFINITION_ID, FAILED_RESULT_DETAIL)]
    assert planner.keeps_failure(plan=plan, running_instance_ids={"instance-global"}) is False
