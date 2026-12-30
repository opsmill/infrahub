from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.events.models import EventMeta
from infrahub.events.schema_change_action import (
    SchemaChangeActionEvent,
    SchemaChangeAppliedEvent,
    SchemaChangeDiscardedEvent,
    SchemaChangeStagedEvent,
)
from infrahub.message_bus import Meta
from infrahub.message_bus.messages import RefreshRegistryStagedSchema

if TYPE_CHECKING:
    from collections.abc import Callable

BRANCH_NAME = "device-serials"
SCHEMA_CHANGE_ID = "18b6a0a2-5c7d-4d0f-9a35-1f2f1f0f7a11"
ACCOUNT_ID = "1c0f6a52-6f0b-4b0c-8a4e-6d3a0b7a9c21"
VERSION = 4
SCHEMA_HASH = "c41d7e90a2b3f568"
INITIATOR_ID = "worker-7f3c"


def build_meta() -> EventMeta:
    branch = Branch(name=BRANCH_NAME)
    return EventMeta(
        branch=branch,
        context=InfrahubContext.init(
            branch=branch,
            account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=ACCOUNT_ID),
        ).to_event_context(),
        account_id=ACCOUNT_ID,
        initiator_id=INITIATOR_ID,
    )


@dataclass(frozen=True)
class EventCase:
    name: str
    build_event: Callable[[EventMeta], SchemaChangeActionEvent]
    expected_event_name: str


STAGED_CASE = EventCase(
    name="staged",
    build_event=lambda meta: SchemaChangeStagedEvent(
        meta=meta, branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID
    ),
    expected_event_name="infrahub.schema_change.staged",
)
DISCARDED_CASE = EventCase(
    name="discarded",
    build_event=lambda meta: SchemaChangeDiscardedEvent(
        meta=meta, branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID
    ),
    expected_event_name="infrahub.schema_change.discarded",
)
APPLIED_CASE = EventCase(
    name="applied",
    build_event=lambda meta: SchemaChangeAppliedEvent(
        meta=meta, branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID, version=VERSION, schema_hash=SCHEMA_HASH
    ),
    expected_event_name="infrahub.schema_change.applied",
)

EVENT_CASES: list[EventCase] = [STAGED_CASE, DISCARDED_CASE, APPLIED_CASE]
EVENT_WITHOUT_RESULT_CASES: list[EventCase] = [STAGED_CASE, DISCARDED_CASE]
"""The events whose payload holds no result of an apply."""


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in EVENT_CASES])
def test_event_names_the_schema_change_and_its_branch_as_its_resource(case: EventCase) -> None:
    event = case.build_event(build_meta())

    assert event.event_name == case.expected_event_name
    assert event.get_resource() == {
        "prefect.resource.id": f"infrahub.schema_change.{SCHEMA_CHANGE_ID}",
        "infrahub.branch.name": BRANCH_NAME,
        "infrahub.schema_change.id": SCHEMA_CHANGE_ID,
    }


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in EVENT_WITHOUT_RESULT_CASES])
def test_event_payload_holds_no_operation_no_diff_and_no_impact(case: EventCase) -> None:
    event = case.build_event(build_meta())

    assert event.get_payload() == {"branch_name": BRANCH_NAME, "schema_change_id": SCHEMA_CHANGE_ID}


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in EVENT_CASES])
def test_event_asks_every_process_to_clear_the_staged_schema_of_its_branch(case: EventCase) -> None:
    event = case.build_event(build_meta())

    assert event.get_messages() == [
        RefreshRegistryStagedSchema(branch=BRANCH_NAME, meta=Meta(initiator_id=INITIATOR_ID))
    ]
