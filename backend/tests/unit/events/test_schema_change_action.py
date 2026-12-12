from __future__ import annotations

from dataclasses import dataclass

import pytest
from prefect.events.schemas.events import RelatedResource, Resource

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.events.models import EventMeta
from infrahub.events.schema_change_action import SchemaChangeDiscardedEvent, SchemaChangeStagedEvent
from infrahub.graphql.types.event import EVENT_TYPES, SchemaChangeEvent
from infrahub.task_manager.event.query import PrefectEventData

BRANCH_NAME = "device-serials"
SCHEMA_CHANGE_ID = "18b6a0a2-5c7d-4d0f-9a35-1f2f1f0f7a11"
ACCOUNT_ID = "1c0f6a52-6f0b-4b0c-8a4e-6d3a0b7a9c21"


def build_meta() -> EventMeta:
    branch = Branch(name=BRANCH_NAME)
    return EventMeta(
        branch=branch,
        context=InfrahubContext.init(
            branch=branch,
            account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=ACCOUNT_ID),
        ).to_event_context(),
        account_id=ACCOUNT_ID,
    )


@dataclass(frozen=True)
class EventCase:
    name: str
    event_class: type[SchemaChangeStagedEvent | SchemaChangeDiscardedEvent]
    expected_event_name: str


EVENT_CASES = [
    EventCase(name="staged", event_class=SchemaChangeStagedEvent, expected_event_name="infrahub.schema_change.staged"),
    EventCase(
        name="discarded",
        event_class=SchemaChangeDiscardedEvent,
        expected_event_name="infrahub.schema_change.discarded",
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in EVENT_CASES])
def test_event_names_the_schema_change_and_its_branch_as_its_resource(case: EventCase) -> None:
    event = case.event_class(meta=build_meta(), branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID)

    assert event.event_name == case.expected_event_name
    assert event.get_resource() == {
        "prefect.resource.id": f"infrahub.schema_change.{SCHEMA_CHANGE_ID}",
        "infrahub.branch.name": BRANCH_NAME,
        "infrahub.schema_change.id": SCHEMA_CHANGE_ID,
    }


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in EVENT_CASES])
def test_event_payload_holds_no_operation_no_diff_and_no_impact(case: EventCase) -> None:
    event = case.event_class(meta=build_meta(), branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID)

    assert event.get_payload() == {"branch_name": BRANCH_NAME, "schema_change_id": SCHEMA_CHANGE_ID}


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in EVENT_CASES])
def test_event_sends_no_message(case: EventCase) -> None:
    event = case.event_class(meta=build_meta(), branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID)

    assert event.get_messages() == []


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in EVENT_CASES])
def test_stored_event_is_read_as_a_schema_change_event_with_the_schema_change_id(case: EventCase) -> None:
    event = case.event_class(meta=build_meta(), branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID)
    stored = PrefectEventData(
        event=event.event_name,
        resource=Resource(event.get_resource()),
        related=[RelatedResource(item) for item in event.get_related()],
        payload=event.get_event_payload(),
    )

    response = stored.to_graphql()

    assert EVENT_TYPES[response["event"]] is SchemaChangeEvent
    assert response["schema_change_id"] == SCHEMA_CHANGE_ID
    assert response["branch"] == BRANCH_NAME
    assert response["account_id"] == ACCOUNT_ID
    assert response["payload"] == {
        "data": {"branch_name": BRANCH_NAME, "schema_change_id": SCHEMA_CHANGE_ID},
        "context": event.meta.context.to_event(),
    }
