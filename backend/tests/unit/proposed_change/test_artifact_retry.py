from dataclasses import replace

import pytest

from infrahub.core.constants import ValidatorConclusion
from infrahub.exceptions import ValidationError
from infrahub.proposed_change.artifact_retry import ArtifactCheckState, ArtifactRunPlan, ArtifactRunPlanner

TARGETS = ["router-1", "router-2", "router-3", "switch-a", "switch-b"]
ARTIFACTS = {"router-1": "artifact-1", "router-2": "artifact-2", "switch-a": "artifact-a", "switch-b": "artifact-b"}


def failed_check(check_id: str, *, target_id: str | None = None, artifact_id: str | None = None) -> ArtifactCheckState:
    return ArtifactCheckState(
        check_id=check_id, target_id=target_id, artifact_id=artifact_id, conclusion=ValidatorConclusion.FAILURE.value
    )


LEGACY = failed_check("failed-1", artifact_id="artifact-1")
UNFINISHED = ArtifactCheckState(
    check_id="unfinished-2",
    target_id="router-2",
    artifact_id="artifact-2",
    conclusion=ValidatorConclusion.UNKNOWN.value,
)
NO_ARTIFACT = failed_check("failed-3", target_id="router-3")
REMOVED = failed_check("removed", target_id="removed-router", artifact_id="artifact-1")
UNIDENTIFIED = failed_check("unidentified")
PASSED = ArtifactCheckState(
    check_id="passed-a", target_id="switch-a", artifact_id="artifact-a", conclusion=ValidatorConclusion.SUCCESS.value
)


def make_planner(*checks: ArtifactCheckState) -> ArtifactRunPlanner:
    return ArtifactRunPlanner(target_ids=TARGETS, artifacts_by_member=ARTIFACTS, unresolved_checks=checks)


def test_failed_retry_reuses_current_and_legacy_checks_in_target_order() -> None:
    planner = make_planner(NO_ARTIFACT, UNFINISHED, LEGACY, REMOVED)

    assert planner.plan_failed_retry(requested_checks=None) == ArtifactRunPlan(
        target_ids=["router-1", "router-2", "router-3"],
        check_ids={"router-1": "failed-1", "router-2": "unfinished-2", "router-3": "failed-3"},
        obsolete_check_ids=["removed"],
        keeps_failure=False,
    )


@pytest.mark.parametrize("artifact_id", [None, "deleted-artifact", "artifact-1"])
def test_stored_target_wins_even_when_the_artifact_points_elsewhere(artifact_id: str | None) -> None:
    check = replace(NO_ARTIFACT, artifact_id=artifact_id)

    assert make_planner(check).plan_failed_retry(requested_checks=None) == ArtifactRunPlan(
        target_ids=["router-3"], check_ids={"router-3": "failed-3"}, obsolete_check_ids=[], keeps_failure=False
    )


@pytest.mark.parametrize("legacy_first", [True, False])
def test_prefer_the_check_with_a_stored_target_over_a_legacy_check(legacy_first: bool) -> None:
    current = failed_check("current", target_id="router-1")
    planner = make_planner(LEGACY, current) if legacy_first else make_planner(current, LEGACY)

    assert planner.plan_changes(changed_target_ids={"router-1"}, requested_checks=None) == ArtifactRunPlan(
        target_ids=["router-1"], check_ids={"router-1": "current"}, obsolete_check_ids=[], keeps_failure=True
    )


def test_change_run_preserves_failures_outside_the_changes_and_removes_departed_targets() -> None:
    planner = make_planner(LEGACY, UNFINISHED, REMOVED)

    assert planner.plan_changes(changed_target_ids={"router-2", "switch-a"}, requested_checks=None) == ArtifactRunPlan(
        target_ids=["router-2", "switch-a"],
        check_ids={"router-2": "unfinished-2"},
        obsolete_check_ids=["removed"],
        keeps_failure=True,
    )


def test_scoped_retry_only_updates_requested_failures() -> None:
    a = failed_check("failed-a", target_id="switch-a")
    b = failed_check("failed-b", target_id="switch-b")
    planner = make_planner(a, b, UNIDENTIFIED, REMOVED)

    assert planner.plan_failed_retry(requested_checks=[b]) == ArtifactRunPlan(
        target_ids=["switch-b"], check_ids={"switch-b": "failed-b"}, obsolete_check_ids=[], keeps_failure=True
    )


def test_scoped_retry_skips_successes_and_keeps_failures_outside_the_scope() -> None:
    planner = make_planner(LEGACY, UNFINISHED, REMOVED)

    assert planner.plan_failed_retry(requested_checks=[LEGACY, PASSED]) == ArtifactRunPlan(
        target_ids=["router-1"], check_ids={"router-1": "failed-1"}, obsolete_check_ids=[], keeps_failure=True
    )


def test_scoped_change_run_renders_requested_targets_that_changed() -> None:
    planner = make_planner(LEGACY, UNIDENTIFIED)

    plan = planner.plan_changes(changed_target_ids={"router-2", "switch-a"}, requested_checks=[LEGACY, PASSED])

    assert plan == ArtifactRunPlan(
        target_ids=["switch-a"], check_ids={"switch-a": "passed-a"}, obsolete_check_ids=[], keeps_failure=True
    )


@pytest.mark.parametrize("check", [REMOVED, failed_check("removed", artifact_id="removed-artifact")])
def test_requested_check_without_a_current_target_is_rejected(check: ArtifactCheckState) -> None:
    planner = make_planner(check)

    with pytest.raises(ValidationError, match="matches no current target"):
        planner.plan_failed_retry(requested_checks=[check])
    with pytest.raises(ValidationError, match="matches no current target"):
        planner.plan_changes(changed_target_ids={"router-1"}, requested_checks=[check])


@pytest.mark.parametrize("conclusion", [ValidatorConclusion.FAILURE, ValidatorConclusion.UNKNOWN])
def test_missing_ids_require_a_fresh_run(conclusion: ValidatorConclusion) -> None:
    check = replace(UNIDENTIFIED, conclusion=conclusion.value)
    planner = make_planner(LEGACY, check, NO_ARTIFACT)

    with pytest.raises(ValidationError, match="Run the artifact checks again"):
        planner.plan_failed_retry(requested_checks=None)
    with pytest.raises(ValidationError, match="Run the artifact checks again"):
        planner.plan_failed_retry(requested_checks=[check])
    with pytest.raises(ValidationError, match="Run the artifact checks again"):
        planner.plan_changes(changed_target_ids={"router-1"}, requested_checks=[check])

    assert planner.plan_changes(changed_target_ids=set(), requested_checks=None) == ArtifactRunPlan(
        target_ids=TARGETS,
        check_ids={"router-1": "failed-1", "router-3": "failed-3"},
        obsolete_check_ids=["unidentified"],
        keeps_failure=False,
    )
