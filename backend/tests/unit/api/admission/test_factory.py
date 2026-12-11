from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub import config
from infrahub.api.admission.constants import RejectionReason
from infrahub.api.admission.controller import Admitted
from infrahub.api.admission.factory import build_admission_controller
from infrahub.api.admission.priority import Priority
from infrahub.workflows.constants import WorkflowPriority

if TYPE_CHECKING:
    from infrahub.database.load_signal import ReferenceQueryLoadTracker

# At the ratio of the tracker below, stress sheds 80% of the requests of a class at random, so a class it gates sheds
# none of this many requests with a probability of 0.2**100.
_ADMISSIONS = 100

pytestmark = pytest.mark.usefixtures("severely_stressed_tracker")


@pytest.fixture
def severely_stressed_tracker(stress_tracker: ReferenceQueryLoadTracker) -> None:
    # A 1 ms floor and a 1 s median give a ratio of 1000, at least 10x the default trigger of every class.
    stress_tracker.record(0.001)
    for _ in range(10):
        stress_tracker.record(1.0)


async def _rejection_reasons(*, priority: Priority) -> set[RejectionReason]:
    settings = config.SETTINGS.active_settings
    settings = settings.model_copy(
        update={"database": settings.database.model_copy(update={"writer_read_priorities": [WorkflowPriority.HIGH]})}
    )
    controller = build_admission_controller(
        settings=settings, admission_observers=[], slot_pool_observers=[], retry_policy_observers=[]
    )

    reasons: set[RejectionReason] = set()
    for _ in range(_ADMISSIONS):
        decision = await controller.admit(priority=priority)
        if isinstance(decision, Admitted):
            controller.release(acquisition=decision.acquisition)
        else:
            reasons.add(decision.reason)
    return reasons


async def test_writer_read_priority_is_not_shed_for_stress() -> None:
    assert await _rejection_reasons(priority=Priority.HIGH) == set()


async def test_priority_not_listed_is_shed_for_stress() -> None:
    assert await _rejection_reasons(priority=Priority.MEDIUM) == {RejectionReason.STRESS}
