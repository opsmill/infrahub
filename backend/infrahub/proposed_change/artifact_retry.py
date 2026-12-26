from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.artifacts.checks import artifact_check_name, artifact_target_name
from infrahub.core.constants import ValidatorConclusion
from infrahub.exceptions import ValidationError

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

UNRESOLVED_CHECK_CONCLUSIONS = (ValidatorConclusion.FAILURE.value, ValidatorConclusion.UNKNOWN.value)


@dataclass(frozen=True)
class ArtifactCheckState:
    check_id: str
    artifact_id: str | None
    name: str | None
    conclusion: str | None

    @property
    def is_unresolved(self) -> bool:
        return self.conclusion in UNRESOLVED_CHECK_CONCLUSIONS


@dataclass(frozen=True)
class ArtifactTarget:
    target_id: str
    label: str | None
    artifact_id: str | None


@dataclass(frozen=True)
class ArtifactRunPlan:
    target_ids: list[str]
    """Targets to render, in the order of the definition's targets."""

    check_ids: dict[str, str]
    """The existing check that the render of a target updates, for targets whose check is already known."""

    obsolete_check_ids: list[str]
    """Unresolved checks that match no current target of the definition."""

    keeps_failure: bool
    """An unresolved check remains that this run neither updates nor deletes."""


class ArtifactRunPlanner:
    """Choose the targets of an artifact validation run from the unresolved checks of the previous run.

    A check matches its target through the artifact it reports on, or by its name when it has no artifact.
    """

    def __init__(
        self, *, artifact_name: str, targets: Sequence[ArtifactTarget], unresolved_checks: Sequence[ArtifactCheckState]
    ) -> None:
        self._target_ids = [target.target_id for target in targets]
        self._target_ids_without_artifact = [target.target_id for target in targets if not target.artifact_id]
        self._targets_by_artifact = {target.artifact_id: target.target_id for target in targets if target.artifact_id}
        self._targets_by_name: dict[str, list[str]] = defaultdict(list)
        for target in targets:
            target_names = {artifact_target_name(display_label=target.label, target_id=target.target_id)}
            # Checks written by earlier versions name a target whose display label is empty by that empty label.
            if target.label is not None:
                target_names.add(target.label)
            for target_name in target_names:
                name = artifact_check_name(artifact_name=artifact_name, target_name=target_name)
                self._targets_by_name[name].append(target.target_id)
        self._unresolved_checks = list(unresolved_checks)

    def plan_failed_retry(
        self, requested_checks: Sequence[ArtifactCheckState] | None, *, retry_target_id: str | None = None
    ) -> ArtifactRunPlan:
        """Plan a run of the unresolved targets, limited to the targets of `requested_checks` when given.

        Without `requested_checks`, an unresolved check that has no artifact and matches no target adds every target
        without an artifact.

        Raises:
            ValidationError: If the requested checks no longer match the selected targets.

        """
        if retry_target_id is not None:
            # A task identifies a single target even when several targets share its display label.
            if not requested_checks or len(requested_checks) != 1:
                raise ValidationError("A target task retry requires exactly one artifact check.")
            check = requested_checks[0]
            if retry_target_id not in self._target_ids_of(check):
                raise ValidationError("The artifact check no longer matches the target of this task.")
            return ArtifactRunPlan(
                target_ids=[retry_target_id] if check.is_unresolved else [],
                check_ids={retry_target_id: check.check_id} if check.is_unresolved else {},
                obsolete_check_ids=[],
                keeps_failure=any(other.check_id != check.check_id for other in self._unresolved_checks),
            )
        if requested_checks is None:
            candidates = set(self._check_ids_by_target(checks=self._unresolved_checks))
            # An unmatched check without an artifact can belong to a target renamed before its first artifact existed.
            if any(not check.artifact_id and not self._target_ids_of(check) for check in self._unresolved_checks):
                candidates.update(self._target_ids_without_artifact)
            return self._plan(candidates=candidates, scoped=False, requested_checks=())
        self._ensure_requested_checks_match_targets(requested_checks=requested_checks)
        unresolved_requested = [check for check in requested_checks if check.is_unresolved]
        return self._plan(
            candidates=self._check_ids_by_target(checks=unresolved_requested),
            scoped=True,
            requested_checks=unresolved_requested,
        )

    def plan_changes(
        self, changed_target_ids: Collection[str], requested_checks: Sequence[ArtifactCheckState] | None
    ) -> ArtifactRunPlan:
        """Plan a run of the changed targets, limited to the targets of `requested_checks` when given."""
        if requested_checks is None:
            return self._plan(candidates=changed_target_ids, scoped=False, requested_checks=())
        self._ensure_requested_checks_match_targets(requested_checks=requested_checks)
        changed = set(changed_target_ids)
        return self._plan(
            candidates=[
                target_id for target_id in self._check_ids_by_target(checks=requested_checks) if target_id in changed
            ],
            scoped=True,
            requested_checks=requested_checks,
        )

    def _target_ids_of(self, check: ArtifactCheckState) -> list[str]:
        if check.artifact_id:
            target_id = self._targets_by_artifact.get(check.artifact_id)
            return [target_id] if target_id else []
        return self._targets_by_name.get(check.name or "", [])

    def _check_ids_by_target(self, checks: Sequence[ArtifactCheckState]) -> dict[str, list[str]]:
        check_ids_by_target: dict[str, list[str]] = defaultdict(list)
        for check in checks:
            for target_id in self._target_ids_of(check):
                check_ids_by_target[target_id].append(check.check_id)
        return check_ids_by_target

    def _ensure_requested_checks_match_targets(self, requested_checks: Sequence[ArtifactCheckState]) -> None:
        for check in requested_checks:
            if not self._target_ids_of(check):
                raise ValidationError(
                    f"The artifact check {check.check_id} matches no current target of the artifact definition. "
                    "Refresh the checks view."
                )

    def _plan(
        self, *, candidates: Collection[str], scoped: bool, requested_checks: Sequence[ArtifactCheckState]
    ) -> ArtifactRunPlan:
        selected = [target_id for target_id in self._target_ids if target_id in candidates]
        checks = [*requested_checks, *self._unresolved_checks]
        by_artifact = self._check_ids_by_target(checks=[check for check in checks if check.artifact_id])
        by_name = self._check_ids_by_target(checks=[check for check in checks if not check.artifact_id])
        check_ids: dict[str, str] = {}
        assigned_check_ids: set[str] = set()
        for target_id in selected:
            # Several targets can share a name, so a target takes the check of its artifact before a check matched by
            # name, and never a check that another target took.
            check_id = next(
                (
                    check_id
                    for check_id in (*by_artifact.get(target_id, ()), *by_name.get(target_id, ()))
                    if check_id not in assigned_check_ids
                ),
                None,
            )
            if check_id:
                check_ids[target_id] = check_id
                assigned_check_ids.add(check_id)

        obsolete_check_ids = (
            [] if scoped else [check.check_id for check in self._unresolved_checks if not self._target_ids_of(check)]
        )
        handled_check_ids = assigned_check_ids.union(obsolete_check_ids)
        keeps_failure = any(check.check_id not in handled_check_ids for check in self._unresolved_checks)

        return ArtifactRunPlan(
            target_ids=selected,
            check_ids=check_ids,
            obsolete_check_ids=obsolete_check_ids,
            keeps_failure=keeps_failure,
        )
