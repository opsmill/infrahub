from dataclasses import dataclass

import pytest
from prefect.context import root_settings_context
from prefect.events.schemas.events import Event, RelatedResource, Resource
from prefect.settings import PREFECT_SERVER_EVENTS_MAXIMUM_RELATED_RESOURCES, temporary_settings
from pydantic import ValidationError

from infrahub.events.limits import (
    MAX_RUN_CONTEXT_RESOURCES,
    get_prefect_max_related_resources,
    get_related_resource_budget,
    get_submission_chunk_size,
)

LEGACY_ENV_VAR = "PREFECT_EVENTS_MAXIMUM_RELATED_RESOURCES"


@dataclass
class ChunkSizeCase:
    name: str
    configured_max: int
    expected: int


CHUNK_SIZE_CASES = [
    ChunkSizeCase(name="one_floored_to_one", configured_max=1, expected=1),  # 1 // 2 == 0 without the floor
    ChunkSizeCase(name="two_floored_to_one", configured_max=2, expected=1),
    ChunkSizeCase(name="ten_halved", configured_max=10, expected=5),
    ChunkSizeCase(name="default_halved", configured_max=500, expected=250),
]


@pytest.mark.parametrize("case", CHUNK_SIZE_CASES, ids=lambda case: case.name)
def test_submission_chunk_size_is_floored_at_one(case: ChunkSizeCase) -> None:
    with temporary_settings({PREFECT_SERVER_EVENTS_MAXIMUM_RELATED_RESOURCES: case.configured_max}):
        assert get_submission_chunk_size() == case.expected


@dataclass
class BudgetCase:
    name: str
    configured_max: int
    expected: int


BUDGET_CASES = [
    BudgetCase(name="one_floored_to_one", configured_max=1, expected=1),  # headroom exceeds the maximum
    BudgetCase(name="twenty_floored_to_one", configured_max=20, expected=1),
    BudgetCase(name="hundred_reserves_the_minimum", configured_max=100, expected=80),  # 100 // 10 < 20
    BudgetCase(name="default_reserves_a_tenth", configured_max=500, expected=450),
    BudgetCase(name="large_reserves_a_tenth", configured_max=5000, expected=4500),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in BUDGET_CASES])
def test_related_resource_budget_reserves_headroom(case: BudgetCase) -> None:
    with temporary_settings({PREFECT_SERVER_EVENTS_MAXIMUM_RELATED_RESOURCES: case.configured_max}):
        assert get_related_resource_budget() == case.expected


def test_the_maximum_follows_the_legacy_name_that_prefect_still_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    """The task manager enforces the value of either variable name, so the budget has to follow both."""
    monkeypatch.delenv("PREFECT_SERVER_EVENTS_MAXIMUM_RELATED_RESOURCES", raising=False)
    monkeypatch.setenv(LEGACY_ENV_VAR, "40")

    with root_settings_context():
        assert get_prefect_max_related_resources() == 40


@dataclass
class SurvivalCase:
    name: str
    configured_max: int


SURVIVAL_CASES = [
    SurvivalCase(name="tenth_reservation", configured_max=500),  # a tenth exceeds the append
    SurvivalCase(name="reservations_meet", configured_max=200),  # a tenth equals the append
    SurvivalCase(name="floor_reservation", configured_max=100),  # the append exceeds a tenth
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in SURVIVAL_CASES])
def test_event_on_the_budget_survives_the_prefect_run_context_append(case: SurvivalCase) -> None:
    """An event emitted on the budget must still carry its run context once Prefect has enlarged it.

    Prefect's events worker attaches only as many run-context resources as fit under the maximum
    and drops the rest, so emitting on the maximum rather than under it costs the event the run
    context it is filtered by. The cases span both sides of the reservation, so the floor is
    covered as well as the proportional part.
    """
    with temporary_settings({PREFECT_SERVER_EVENTS_MAXIMUM_RELATED_RESOURCES: case.configured_max}):
        event = Event(
            event="infrahub.node.updated",
            resource=Resource({"prefect.resource.id": "infrahub.node.abc"}),
            related=[
                RelatedResource(
                    {"prefect.resource.id": f"infrahub.node.{index}", "prefect.resource.role": "infrahub.related.node"}
                )
                for index in range(get_related_resource_budget())
            ],
        )
        event.related += [
            RelatedResource({"prefect.resource.id": f"prefect.tag.{index}", "prefect.resource.role": "tag"})
            for index in range(MAX_RUN_CONTEXT_RESOURCES)
        ]

        assert len(event.related) <= get_prefect_max_related_resources()
        Event.model_validate(event.model_dump())


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in SURVIVAL_CASES])
def test_event_on_the_maximum_is_rejected_after_the_prefect_run_context_append(case: SurvivalCase) -> None:
    """An event emitted on the maximum is refused once Prefect has enlarged it.

    This is the failure the budget exists to prevent, and the control that proves the reservation
    does real work: an event that leaves on the maximum has no room for the in-place run-context
    append, so the enlarged event lands above the limit and no longer validates. Building the same
    event on the budget instead is what the companion test shows still validates.
    """
    with temporary_settings({PREFECT_SERVER_EVENTS_MAXIMUM_RELATED_RESOURCES: case.configured_max}):
        event = Event(
            event="infrahub.node.updated",
            resource=Resource({"prefect.resource.id": "infrahub.node.abc"}),
            related=[
                RelatedResource(
                    {"prefect.resource.id": f"infrahub.node.{index}", "prefect.resource.role": "infrahub.related.node"}
                )
                for index in range(get_prefect_max_related_resources())
            ],
        )
        event.related += [
            RelatedResource({"prefect.resource.id": f"prefect.tag.{index}", "prefect.resource.role": "tag"})
            for index in range(MAX_RUN_CONTEXT_RESOURCES)
        ]

        assert len(event.related) > get_prefect_max_related_resources()
        with pytest.raises(ValidationError, match=r"The maximum number of related resources is \d+"):
            Event.model_validate(event.model_dump())
