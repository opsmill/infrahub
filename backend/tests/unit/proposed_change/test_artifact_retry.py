from collections.abc import Callable
from dataclasses import dataclass

import pytest

from infrahub.core.constants import ValidatorConclusion
from infrahub.exceptions import ValidationError
from infrahub.proposed_change.artifact_retry import (
    ArtifactCheckState,
    ArtifactRunPlan,
    ArtifactRunPlanner,
    ArtifactTarget,
)

ARTIFACT_NAME = "config"
TARGETS = [
    ArtifactTarget(target_id="router-1", label="router-1", artifact_id="artifact-1"),
    ArtifactTarget(target_id="router-2", label="router-2", artifact_id="artifact-2"),
    ArtifactTarget(target_id="router-3", label="router-3", artifact_id=None),
    ArtifactTarget(target_id="switch-a", label="switch", artifact_id="artifact-a"),
    ArtifactTarget(target_id="switch-b", label="switch", artifact_id="artifact-b"),
]
FAILED_BY_ARTIFACT = ArtifactCheckState(
    check_id="failed-1",
    target_id=None,
    artifact_id="artifact-1",
    name="config: router-1",
    conclusion=ValidatorConclusion.FAILURE.value,
)
UNFINISHED_BY_ARTIFACT = ArtifactCheckState(
    check_id="unfinished-2",
    target_id=None,
    artifact_id="artifact-2",
    name="config: router-2",
    conclusion=ValidatorConclusion.UNKNOWN.value,
)
FAILED_BY_NAME = ArtifactCheckState(
    check_id="failed-3",
    target_id=None,
    artifact_id=None,
    name="config: router-3",
    conclusion=ValidatorConclusion.FAILURE.value,
)
FAILED_OF_REMOVED_TARGET = ArtifactCheckState(
    check_id="failed-removed",
    target_id=None,
    artifact_id="artifact-removed",
    name="config: router-1",
    conclusion=ValidatorConclusion.FAILURE.value,
)
PASSED_SWITCH = ArtifactCheckState(
    check_id="passed-a",
    target_id=None,
    artifact_id="artifact-a",
    name="config: switch",
    conclusion=ValidatorConclusion.SUCCESS.value,
)


def make_planner(*unresolved_checks: ArtifactCheckState) -> ArtifactRunPlanner:
    return ArtifactRunPlanner(artifact_name=ARTIFACT_NAME, targets=TARGETS, unresolved_checks=unresolved_checks)


def test_failed_retry_renders_the_targets_of_unresolved_checks() -> None:
    planner = make_planner(FAILED_BY_ARTIFACT, UNFINISHED_BY_ARTIFACT, FAILED_BY_NAME, FAILED_OF_REMOVED_TARGET)

    assert planner.plan_failed_retry(requested_checks=None) == ArtifactRunPlan(
        target_ids=["router-1", "router-2", "router-3"],
        check_ids={"router-1": "failed-1", "router-2": "unfinished-2", "router-3": "failed-3"},
        obsolete_check_ids=["failed-removed"],
        keeps_failure=False,
    )


@dataclass
class UnmatchedCheckCase:
    name: str
    targets: list[ArtifactTarget]
    check: ArtifactCheckState
    expected_target_ids: list[str]


UNMATCHED_CHECK_CASES: list[UnmatchedCheckCase] = [
    UnmatchedCheckCase(
        name="target_renamed_before_its_first_artifact",
        targets=TARGETS,
        check=ArtifactCheckState(
            check_id="failed-renamed",
            target_id=None,
            artifact_id=None,
            name="config: router-three",
            conclusion=ValidatorConclusion.FAILURE.value,
        ),
        expected_target_ids=["router-3"],
    ),
    UnmatchedCheckCase(
        name="artifact_renamed_before_its_first_render",
        targets=TARGETS,
        check=ArtifactCheckState(
            check_id="failed-renamed",
            target_id=None,
            artifact_id=None,
            name="startup-config: router-3",
            conclusion=ValidatorConclusion.FAILURE.value,
        ),
        expected_target_ids=["router-3"],
    ),
    UnmatchedCheckCase(
        name="check_without_an_artifact_when_every_target_has_one",
        targets=[target for target in TARGETS if target.artifact_id],
        check=ArtifactCheckState(
            check_id="failed-renamed",
            target_id=None,
            artifact_id=None,
            name="config: router-three",
            conclusion=ValidatorConclusion.FAILURE.value,
        ),
        expected_target_ids=[],
    ),
    UnmatchedCheckCase(
        name="check_with_an_artifact_selects_no_target",
        targets=TARGETS,
        check=FAILED_OF_REMOVED_TARGET,
        expected_target_ids=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in UNMATCHED_CHECK_CASES])
def test_failed_retry_targets_when_a_check_matches_no_target(
    test_case: UnmatchedCheckCase,
) -> None:
    planner = ArtifactRunPlanner(
        artifact_name=ARTIFACT_NAME, targets=test_case.targets, unresolved_checks=[test_case.check]
    )

    assert planner.plan_failed_retry(requested_checks=None) == ArtifactRunPlan(
        target_ids=test_case.expected_target_ids,
        check_ids={},
        obsolete_check_ids=[test_case.check.check_id],
        keeps_failure=False,
    )


@dataclass
class UnlabeledTargetCase:
    name: str
    label: str | None
    check_name: str


UNLABELED_TARGET_CASES: list[UnlabeledTargetCase] = [
    UnlabeledTargetCase(name="missing_label_named_by_id", label=None, check_name="config: router-9"),
    UnlabeledTargetCase(name="empty_label_named_by_id", label="", check_name="config: router-9"),
    UnlabeledTargetCase(name="empty_label_named_by_empty_label", label="", check_name="config: "),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in UNLABELED_TARGET_CASES])
def test_a_target_without_a_label_matches_its_check_by_name(test_case: UnlabeledTargetCase) -> None:
    planner = ArtifactRunPlanner(
        artifact_name=ARTIFACT_NAME,
        targets=[ArtifactTarget(target_id="router-9", label=test_case.label, artifact_id=None)],
        unresolved_checks=[
            ArtifactCheckState(
                check_id="failed-9",
                target_id=None,
                artifact_id=None,
                name=test_case.check_name,
                conclusion=ValidatorConclusion.FAILURE.value,
            )
        ],
    )

    assert planner.plan_failed_retry(requested_checks=None) == ArtifactRunPlan(
        target_ids=["router-9"], check_ids={"router-9": "failed-9"}, obsolete_check_ids=[], keeps_failure=False
    )


@dataclass
class SharedNameCase:
    name: str
    unresolved_check_ids: list[str]
    expected: ArtifactRunPlan


SHARED_NAME_CASES: list[SharedNameCase] = [
    SharedNameCase(
        name="one_check_is_updated_by_one_target",
        unresolved_check_ids=["failed-switch-1"],
        expected=ArtifactRunPlan(
            target_ids=["switch-a", "switch-b"],
            check_ids={"switch-a": "failed-switch-1"},
            obsolete_check_ids=[],
            keeps_failure=False,
        ),
    ),
    SharedNameCase(
        name="each_target_updates_its_own_check",
        unresolved_check_ids=["failed-switch-1", "failed-switch-2"],
        expected=ArtifactRunPlan(
            target_ids=["switch-a", "switch-b"],
            check_ids={"switch-a": "failed-switch-1", "switch-b": "failed-switch-2"},
            obsolete_check_ids=[],
            keeps_failure=False,
        ),
    ),
    SharedNameCase(
        name="a_check_that_no_target_updates_keeps_the_failure",
        unresolved_check_ids=["failed-switch-1", "failed-switch-2", "failed-switch-3"],
        expected=ArtifactRunPlan(
            target_ids=["switch-a", "switch-b"],
            check_ids={"switch-a": "failed-switch-1", "switch-b": "failed-switch-2"},
            obsolete_check_ids=[],
            keeps_failure=True,
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in SHARED_NAME_CASES])
def test_checks_matched_by_a_shared_name(test_case: SharedNameCase) -> None:
    planner = make_planner(
        *(
            ArtifactCheckState(
                check_id=check_id,
                target_id=None,
                artifact_id=None,
                name="config: switch",
                conclusion=ValidatorConclusion.FAILURE.value,
            )
            for check_id in test_case.unresolved_check_ids
        )
    )

    assert planner.plan_failed_retry(requested_checks=None) == test_case.expected


FAILED_OF_SWITCH_A = ArtifactCheckState(
    check_id="failed-switch-a",
    target_id=None,
    artifact_id="artifact-a",
    name="config: switch",
    conclusion=ValidatorConclusion.FAILURE.value,
)
FAILED_BY_SHARED_NAME = ArtifactCheckState(
    check_id="failed-by-name",
    target_id=None,
    artifact_id=None,
    name="config: switch",
    conclusion=ValidatorConclusion.FAILURE.value,
)


@dataclass
class ArtifactBeforeNameCase:
    name: str
    unresolved_checks: list[ArtifactCheckState]
    requested_checks: list[ArtifactCheckState] | None


ARTIFACT_BEFORE_NAME_CASES: list[ArtifactBeforeNameCase] = [
    ArtifactBeforeNameCase(
        name="check_matched_by_name_read_first",
        unresolved_checks=[FAILED_BY_SHARED_NAME, FAILED_OF_SWITCH_A],
        requested_checks=None,
    ),
    ArtifactBeforeNameCase(
        name="check_matched_by_artifact_read_first",
        unresolved_checks=[FAILED_OF_SWITCH_A, FAILED_BY_SHARED_NAME],
        requested_checks=None,
    ),
    ArtifactBeforeNameCase(
        name="check_matched_by_name_requested",
        unresolved_checks=[FAILED_BY_SHARED_NAME, FAILED_OF_SWITCH_A],
        requested_checks=[FAILED_BY_SHARED_NAME],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in ARTIFACT_BEFORE_NAME_CASES])
def test_a_target_takes_the_check_of_its_artifact_before_a_check_matched_by_name(
    test_case: ArtifactBeforeNameCase,
) -> None:
    planner = make_planner(*test_case.unresolved_checks)

    assert planner.plan_failed_retry(requested_checks=test_case.requested_checks) == ArtifactRunPlan(
        target_ids=["switch-a", "switch-b"],
        check_ids={"switch-a": "failed-switch-a", "switch-b": "failed-by-name"},
        obsolete_check_ids=[],
        keeps_failure=False,
    )


def failed_check(*, check_id: str, target_id: str, artifact_id: str | None, name: str) -> ArtifactCheckState:
    return ArtifactCheckState(
        check_id=check_id,
        target_id=target_id,
        artifact_id=artifact_id,
        name=name,
        conclusion=ValidatorConclusion.FAILURE.value,
    )


@dataclass
class StoredTargetCase:
    name: str
    unresolved_checks: list[ArtifactCheckState]
    expected: ArtifactRunPlan


STORED_TARGET_CASES: list[StoredTargetCase] = [
    StoredTargetCase(
        name="renamed_target_with_an_artifact_and_a_check_without_one",
        unresolved_checks=[
            failed_check(check_id="failed-renamed", target_id="router-1", artifact_id=None, name="config: router-one")
        ],
        expected=ArtifactRunPlan(
            target_ids=["router-1"],
            check_ids={"router-1": "failed-renamed"},
            obsolete_check_ids=[],
            keeps_failure=False,
        ),
    ),
    StoredTargetCase(
        name="target_whose_artifact_was_deleted",
        unresolved_checks=[
            failed_check(
                check_id="failed-deleted-artifact",
                target_id="router-3",
                artifact_id="artifact-deleted",
                name="config: router-3",
            )
        ],
        expected=ArtifactRunPlan(
            target_ids=["router-3"],
            check_ids={"router-3": "failed-deleted-artifact"},
            obsolete_check_ids=[],
            keeps_failure=False,
        ),
    ),
    StoredTargetCase(
        name="target_that_left_the_definition",
        unresolved_checks=[
            failed_check(check_id="failed-left", target_id="router-left", artifact_id=None, name="config: router-1")
        ],
        expected=ArtifactRunPlan(target_ids=[], check_ids={}, obsolete_check_ids=["failed-left"], keeps_failure=False),
    ),
    StoredTargetCase(
        name="targets_with_the_same_label_and_a_target_that_left",
        unresolved_checks=[
            failed_check(check_id="failed-switch-b", target_id="switch-b", artifact_id=None, name="config: switch"),
            failed_check(
                check_id="failed-switch-left", target_id="switch-left", artifact_id=None, name="config: switch"
            ),
            failed_check(check_id="failed-switch-a", target_id="switch-a", artifact_id=None, name="config: switch"),
        ],
        expected=ArtifactRunPlan(
            target_ids=["switch-a", "switch-b"],
            check_ids={"switch-a": "failed-switch-a", "switch-b": "failed-switch-b"},
            obsolete_check_ids=["failed-switch-left"],
            keeps_failure=False,
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in STORED_TARGET_CASES])
def test_failed_retry_matches_a_check_to_the_target_it_stores(test_case: StoredTargetCase) -> None:
    planner = make_planner(*test_case.unresolved_checks)

    assert planner.plan_failed_retry(requested_checks=None) == test_case.expected


@dataclass
class ChangeRunCase:
    name: str
    unresolved_checks: list[ArtifactCheckState]
    changed_target_ids: set[str]
    expected: ArtifactRunPlan


CHANGE_RUN_CASES: list[ChangeRunCase] = [
    ChangeRunCase(
        name="unresolved_target_outside_the_changes_keeps_the_failure",
        unresolved_checks=[FAILED_BY_ARTIFACT, UNFINISHED_BY_ARTIFACT],
        changed_target_ids={"router-2", "switch-a"},
        expected=ArtifactRunPlan(
            target_ids=["router-2", "switch-a"],
            check_ids={"router-2": "unfinished-2"},
            obsolete_check_ids=[],
            keeps_failure=True,
        ),
    ),
    ChangeRunCase(
        name="every_unresolved_target_rendered_keeps_no_failure",
        unresolved_checks=[FAILED_BY_ARTIFACT, FAILED_BY_NAME],
        changed_target_ids={"router-1", "router-3"},
        expected=ArtifactRunPlan(
            target_ids=["router-1", "router-3"],
            check_ids={"router-1": "failed-1", "router-3": "failed-3"},
            obsolete_check_ids=[],
            keeps_failure=False,
        ),
    ),
    ChangeRunCase(
        name="check_of_a_removed_target_is_deleted_and_keeps_no_failure",
        unresolved_checks=[FAILED_OF_REMOVED_TARGET],
        changed_target_ids=set(),
        expected=ArtifactRunPlan(
            target_ids=[], check_ids={}, obsolete_check_ids=["failed-removed"], keeps_failure=False
        ),
    ),
    ChangeRunCase(
        name="changed_target_leaves_the_check_of_another_target_with_the_same_label",
        unresolved_checks=[
            failed_check(check_id="failed-switch-a", target_id="switch-a", artifact_id=None, name="config: switch")
        ],
        changed_target_ids={"switch-b"},
        expected=ArtifactRunPlan(target_ids=["switch-b"], check_ids={}, obsolete_check_ids=[], keeps_failure=True),
    ),
    ChangeRunCase(
        name="changed_target_takes_the_check_that_stores_it_before_a_check_matched_by_name",
        unresolved_checks=[
            FAILED_BY_SHARED_NAME,
            failed_check(check_id="failed-switch-b", target_id="switch-b", artifact_id=None, name="config: switch"),
        ],
        changed_target_ids={"switch-b"},
        expected=ArtifactRunPlan(
            target_ids=["switch-b"],
            check_ids={"switch-b": "failed-switch-b"},
            obsolete_check_ids=[],
            keeps_failure=True,
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in CHANGE_RUN_CASES])
def test_change_run_renders_changed_targets(test_case: ChangeRunCase) -> None:
    planner = make_planner(*test_case.unresolved_checks)

    assert planner.plan_changes(changed_target_ids=test_case.changed_target_ids, requested_checks=None) == (
        test_case.expected
    )


def test_scoped_failed_retry_renders_only_requested_unresolved_checks() -> None:
    planner = make_planner(FAILED_BY_ARTIFACT, UNFINISHED_BY_ARTIFACT, FAILED_OF_REMOVED_TARGET)

    assert planner.plan_failed_retry(requested_checks=[FAILED_BY_ARTIFACT, PASSED_SWITCH]) == ArtifactRunPlan(
        target_ids=["router-1"],
        check_ids={"router-1": "failed-1"},
        obsolete_check_ids=[],
        keeps_failure=True,
    )


def test_scoped_change_run_renders_requested_targets_that_changed() -> None:
    planner = make_planner(FAILED_BY_ARTIFACT)

    plan = planner.plan_changes(
        changed_target_ids={"router-2", "switch-a"}, requested_checks=[FAILED_BY_ARTIFACT, PASSED_SWITCH]
    )

    assert plan == ArtifactRunPlan(
        target_ids=["switch-a"], check_ids={"switch-a": "passed-a"}, obsolete_check_ids=[], keeps_failure=True
    )


def test_scoped_failed_retry_renders_only_the_target_that_the_requested_check_stores() -> None:
    check_of_switch_a = failed_check(
        check_id="failed-switch-a", target_id="switch-a", artifact_id=None, name="config: switch"
    )
    check_of_switch_b = failed_check(
        check_id="failed-switch-b", target_id="switch-b", artifact_id=None, name="config: switch"
    )
    planner = make_planner(check_of_switch_a, check_of_switch_b)

    assert planner.plan_failed_retry(requested_checks=[check_of_switch_b]) == ArtifactRunPlan(
        target_ids=["switch-b"],
        check_ids={"switch-b": "failed-switch-b"},
        obsolete_check_ids=[],
        keeps_failure=True,
    )


def test_requested_check_whose_stored_target_left_the_definition_is_rejected() -> None:
    check = failed_check(check_id="failed-left", target_id="router-left", artifact_id=None, name="config: router-1")
    planner = make_planner(check)

    with pytest.raises(
        ValidationError,
        match=r"^The artifact check failed-left matches no current target of the artifact definition\. "
        r"Refresh the checks view\.$",
    ):
        planner.plan_failed_retry(requested_checks=[check])


@dataclass
class RejectedRequestCase:
    name: str
    plan: Callable[[ArtifactRunPlanner, list[ArtifactCheckState]], ArtifactRunPlan]


REJECTED_REQUEST_CASES: list[RejectedRequestCase] = [
    RejectedRequestCase(
        name="failed_retry",
        plan=lambda planner, requested: planner.plan_failed_retry(requested_checks=requested),
    ),
    RejectedRequestCase(
        name="change_run",
        plan=lambda planner, requested: planner.plan_changes(
            changed_target_ids={"router-1"}, requested_checks=requested
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REJECTED_REQUEST_CASES])
def test_requested_check_without_a_current_target_is_rejected(test_case: RejectedRequestCase) -> None:
    planner = make_planner(FAILED_OF_REMOVED_TARGET)

    with pytest.raises(
        ValidationError,
        match=r"^The artifact check failed-removed matches no current target of the artifact definition\. "
        r"Refresh the checks view\.$",
    ):
        test_case.plan(planner, [FAILED_OF_REMOVED_TARGET])
