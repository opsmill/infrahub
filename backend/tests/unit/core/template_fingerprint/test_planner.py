from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.template_fingerprint.models import (
    FingerprintKey,
    FingerprintPlan,
    RecordedFingerprint,
    SchemaFingerprints,
    TemplateFamily,
)
from infrahub.core.template_fingerprint.planner import TemplateFingerprintPlanner

FAMILY = TemplateFamily.DISPLAY_LABEL_JINJA2
DEFAULT = "main"


def _recorded(branch: str, kind: str, fingerprint: str) -> RecordedFingerprint:
    return RecordedFingerprint(key=FingerprintKey(family=FAMILY, branch=branch, kind=kind), fingerprint=fingerprint)


def _key(branch: str, kind: str) -> FingerprintKey:
    return FingerprintKey(family=FAMILY, branch=branch, kind=kind)


@dataclass(frozen=True)
class PlanCase:
    name: str
    by_branch: dict[str, dict[str, str]]
    recorded: list[RecordedFingerprint]
    event_branch: str | None
    expected: FingerprintPlan
    branch_deleted: bool = False


NOTHING = FingerprintPlan(to_recompute=[], to_record=[], to_delete=[], skipped_identical=[])

PLAN_CASES = [
    PlanCase(
        name="record-of-branch-out-of-scope-is-deleted",
        by_branch={DEFAULT: {"TestCar": "h1"}},
        recorded=[_recorded(DEFAULT, "TestCar", "h1"), _recorded("gone", "TestCar", "h1")],
        event_branch=DEFAULT,
        expected=FingerprintPlan(
            to_recompute=[], to_record=[], to_delete=[_key("gone", "TestCar")], skipped_identical=[]
        ),
    ),
    PlanCase(
        name="record-of-kind-without-template-on-in-scope-branch-is-deleted",
        by_branch={DEFAULT: {"TestCar": "h1"}, "b1": {"TestCar": "h1"}},
        recorded=[
            _recorded(DEFAULT, "TestCar", "h1"),
            _recorded("b1", "TestCar", "h1"),
            _recorded("b1", "TestPerson", "h2"),
        ],
        event_branch=DEFAULT,
        expected=FingerprintPlan(
            to_recompute=[], to_record=[], to_delete=[_key("b1", "TestPerson")], skipped_identical=[]
        ),
    ),
    PlanCase(
        name="branch-deleted-records-and-recomputes-nothing",
        by_branch={DEFAULT: {"TestCar": "h1"}, "b1": {"TestCar": "h2"}},
        recorded=[],
        event_branch="b1",
        branch_deleted=True,
        expected=NOTHING,
    ),
    PlanCase(
        name="no-event-branch-records-and-recomputes-nothing",
        by_branch={DEFAULT: {"TestCar": "h1"}},
        recorded=[],
        event_branch=None,
        expected=NOTHING,
    ),
    PlanCase(
        name="event-branch-out-of-scope-records-and-recomputes-nothing-but-still-deletes",
        by_branch={DEFAULT: {"TestCar": "h1"}},
        recorded=[_recorded("b1", "TestCar", "h2")],
        event_branch="b1",
        expected=FingerprintPlan(
            to_recompute=[], to_record=[], to_delete=[_key("b1", "TestCar")], skipped_identical=[]
        ),
    ),
    PlanCase(
        name="recorded-equal-to-schema-does-nothing",
        by_branch={DEFAULT: {"TestCar": "h1"}, "b1": {"TestCar": "h2"}},
        recorded=[_recorded(DEFAULT, "TestCar", "h1"), _recorded("b1", "TestCar", "h2")],
        event_branch="b1",
        expected=NOTHING,
    ),
    PlanCase(
        name="default-branch-missing-record-recomputes-and-records",
        by_branch={DEFAULT: {"TestCar": "h1"}},
        recorded=[],
        event_branch=DEFAULT,
        expected=FingerprintPlan(
            to_recompute=["TestCar"],
            to_record=[_recorded(DEFAULT, "TestCar", "h1")],
            to_delete=[],
            skipped_identical=[],
        ),
    ),
    PlanCase(
        name="default-branch-different-record-recomputes-and-records",
        by_branch={DEFAULT: {"TestCar": "h-new"}},
        recorded=[_recorded(DEFAULT, "TestCar", "h-old")],
        event_branch=DEFAULT,
        expected=FingerprintPlan(
            to_recompute=["TestCar"],
            to_record=[_recorded(DEFAULT, "TestCar", "h-new")],
            to_delete=[],
            skipped_identical=[],
        ),
    ),
    PlanCase(
        name="other-branch-template-identical-to-default-is-skipped-and-recorded",
        by_branch={DEFAULT: {"TestCar": "h1"}, "b1": {"TestCar": "h1"}},
        recorded=[_recorded(DEFAULT, "TestCar", "h1")],
        event_branch="b1",
        expected=FingerprintPlan(
            to_recompute=[], to_record=[_recorded("b1", "TestCar", "h1")], to_delete=[], skipped_identical=["TestCar"]
        ),
    ),
    PlanCase(
        name="other-branch-template-different-from-default-recomputes-and-records",
        by_branch={DEFAULT: {"TestCar": "h1"}, "b1": {"TestCar": "h2"}},
        recorded=[_recorded(DEFAULT, "TestCar", "h1"), _recorded("b1", "TestCar", "h1")],
        event_branch="b1",
        expected=FingerprintPlan(
            to_recompute=["TestCar"], to_record=[_recorded("b1", "TestCar", "h2")], to_delete=[], skipped_identical=[]
        ),
    ),
    PlanCase(
        name="other-branch-kind-missing-on-default-recomputes-and-records",
        by_branch={DEFAULT: {"TestCar": "h1"}, "b1": {"TestCar": "h1", "TestBike": "h3"}},
        recorded=[_recorded("b1", "TestCar", "h1")],
        event_branch="b1",
        expected=FingerprintPlan(
            to_recompute=["TestBike"], to_record=[_recorded("b1", "TestBike", "h3")], to_delete=[], skipped_identical=[]
        ),
    ),
    PlanCase(
        name="records-of-other-branches-are-never-written",
        by_branch={DEFAULT: {"TestCar": "h1"}, "b1": {"TestCar": "h2"}, "b2": {"TestCar": "h3"}},
        recorded=[],
        event_branch="b1",
        expected=FingerprintPlan(
            to_recompute=["TestCar"], to_record=[_recorded("b1", "TestCar", "h2")], to_delete=[], skipped_identical=[]
        ),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in PLAN_CASES])
def test_plan(case: PlanCase) -> None:
    planner = TemplateFingerprintPlanner(
        default_branch=DEFAULT, event_branch=case.event_branch, branch_deleted=case.branch_deleted
    )

    plan = planner.plan(schema=SchemaFingerprints(family=FAMILY, by_branch=case.by_branch), recorded=case.recorded)

    assert plan == case.expected
