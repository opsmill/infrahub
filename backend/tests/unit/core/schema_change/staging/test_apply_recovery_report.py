from __future__ import annotations

import re
from dataclasses import dataclass

import pytest

from infrahub.core.schema_change.staging.apply_recoverer import (
    StagedApplyRecoveryAction,
    StagedApplyRecoveryOutcome,
    StagedApplyRecoveryReport,
)
from infrahub.core.timestamp import Timestamp

ERROR = "No worker holds the lock of the apply."


@dataclass(frozen=True)
class ImpossibleReportCase:
    name: str
    outcome: StagedApplyRecoveryOutcome
    error: str | None
    message: str


IMPOSSIBLE_REPORT_CASES: list[ImpossibleReportCase] = [
    ImpossibleReportCase(
        name="refused_without_an_error",
        outcome=StagedApplyRecoveryOutcome.REFUSED,
        error=None,
        message="A report with the outcome refused must hold an error",
    ),
    ImpossibleReportCase(
        name="failed_without_an_error",
        outcome=StagedApplyRecoveryOutcome.FAILED,
        error=None,
        message="A report with the outcome failed must hold an error",
    ),
    ImpossibleReportCase(
        name="recovered_with_an_error",
        outcome=StagedApplyRecoveryOutcome.RECOVERED,
        error=ERROR,
        message="A report with the outcome recovered must not hold an error",
    ),
    ImpossibleReportCase(
        name="recoverable_with_an_error",
        outcome=StagedApplyRecoveryOutcome.RECOVERABLE,
        error=ERROR,
        message="A report with the outcome recoverable must not hold an error",
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in IMPOSSIBLE_REPORT_CASES])
def test_report_refuses_an_error_that_does_not_match_its_outcome(case: ImpossibleReportCase) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(case.message)}$"):
        StagedApplyRecoveryReport(
            branch="device-serials",
            action=StagedApplyRecoveryAction.ROLLBACK,
            schema_change_id="18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d",
            application_id="3c4d5e6f-0000-4000-8000-000000000002",
            at=Timestamp("2026-03-02T09:00:00.000000Z"),
            outcome=case.outcome,
            error=case.error,
        )


@dataclass(frozen=True)
class ImpossibleApplicationCase:
    name: str
    action: StagedApplyRecoveryAction
    application_id: str | None
    message: str


IMPOSSIBLE_APPLICATION_CASES: list[ImpossibleApplicationCase] = [
    ImpossibleApplicationCase(
        name="rollback_without_an_application",
        action=StagedApplyRecoveryAction.ROLLBACK,
        application_id=None,
        message="A report with the action rollback must hold an application",
    ),
    ImpossibleApplicationCase(
        name="lock_clearing_with_an_application",
        action=StagedApplyRecoveryAction.LOCK_CLEARING,
        application_id="3c4d5e6f-0000-4000-8000-000000000002",
        message="A report with the action lock_clearing must not hold an application",
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in IMPOSSIBLE_APPLICATION_CASES])
def test_report_refuses_an_application_that_does_not_match_its_action(case: ImpossibleApplicationCase) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(case.message)}$"):
        StagedApplyRecoveryReport(
            branch="device-serials",
            action=case.action,
            schema_change_id=None,
            application_id=case.application_id,
            at=None,
            outcome=StagedApplyRecoveryOutcome.RECOVERED,
            error=None,
        )
