from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.constants import ValidatorConclusion
from infrahub.exceptions import ValidationError

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

UNRESOLVED_CHECK_CONCLUSIONS = (ValidatorConclusion.FAILURE.value, ValidatorConclusion.UNKNOWN.value)
FRESH_RUN_REQUIRED = (
    "An artifact check has neither a target ID nor an artifact ID. "
    "Run the artifact checks again without selecting individual checks or retrying only failures."
)


@dataclass(frozen=True)
class ArtifactCheckState:
    check_id: str
    target_id: str | None
    artifact_id: str | None
    conclusion: str | None

    @property
    def missing_identity(self) -> bool:
        return self.target_id is None and self.artifact_id is None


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
    """Select artifact targets and reuse their check IDs within one validator."""

    def __init__(
        self,
        *,
        target_ids: Sequence[str],
        artifacts_by_member: Mapping[str, str],
        unresolved_checks: Sequence[ArtifactCheckState],
    ) -> None:
        self._targets = dict.fromkeys(target_ids)
        self._target_by_artifact = {artifact: member for member, artifact in artifacts_by_member.items()}
        self._unresolved_ids = {check.check_id for check in unresolved_checks}
        self.requires_fresh_run = any(check.missing_identity for check in unresolved_checks)
        self._check_ids: dict[str, str] = {}
        self._obsolete: list[str] = []
        for check in unresolved_checks:
            target_id = self._target_id(check)
            if target_id is None or target_id not in self._targets:
                self._obsolete.append(check.check_id)
            elif check.target_id is not None or target_id not in self._check_ids:
                self._check_ids[target_id] = check.check_id

    def _target_id(self, check: ArtifactCheckState) -> str | None:
        if check.target_id is not None:
            return check.target_id
        if check.artifact_id is not None:
            return self._target_by_artifact.get(check.artifact_id)
        return None

    def plan_failed_retry(self, requested_checks: Sequence[ArtifactCheckState] | None) -> ArtifactRunPlan:
        if requested_checks is None:
            if self.requires_fresh_run:
                raise ValidationError(FRESH_RUN_REQUIRED)
            return self._plan(self._check_ids)
        selected = self._requested_check_ids(requested_checks, failed_only=True)
        return self._plan(selected, requested=selected)

    def plan_changes(
        self, changed_target_ids: Collection[str], requested_checks: Sequence[ArtifactCheckState] | None
    ) -> ArtifactRunPlan:
        if requested_checks is None:
            return self._plan(self._targets if self.requires_fresh_run else changed_target_ids)
        requested = self._requested_check_ids(requested_checks, failed_only=False)
        return self._plan(requested.keys() & changed_target_ids, requested=requested)

    def _requested_check_ids(self, checks: Sequence[ArtifactCheckState], *, failed_only: bool) -> dict[str, str]:
        selected: dict[str, str] = {}
        for check in checks:
            if check.missing_identity:
                raise ValidationError(FRESH_RUN_REQUIRED)
            target_id = self._target_id(check)
            if target_id is None or target_id not in self._targets:
                raise ValidationError(
                    f"The artifact check {check.check_id} matches no current target of the artifact definition. "
                    "Refresh the checks view."
                )
            if not failed_only or check.conclusion in UNRESOLVED_CHECK_CONCLUSIONS:
                selected[target_id] = check.check_id
        return selected

    def _plan(self, candidates: Collection[str], *, requested: dict[str, str] | None = None) -> ArtifactRunPlan:
        selected = [target for target in self._targets if target in candidates]
        existing = self._check_ids if requested is None else requested
        check_ids = {target: existing[target] for target in selected if target in existing}
        obsolete = self._obsolete if requested is None else []
        handled = set(check_ids.values()).union(obsolete)
        return ArtifactRunPlan(
            target_ids=selected,
            check_ids=check_ids,
            obsolete_check_ids=obsolete,
            keeps_failure=not self._unresolved_ids.issubset(handled),
        )
