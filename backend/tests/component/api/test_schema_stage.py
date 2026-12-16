"""Staging a schema change through `POST /api/schema/stage`, with the calculation of its impact submitted and not run."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from functools import partial
from typing import TYPE_CHECKING, Any

import pytest
from fastapi import FastAPI

from infrahub.api.schema import get_schema_candidate_builder, get_staged_apply_gate, get_staging_event_service
from infrahub.core.account import GlobalPermission
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import GlobalPermissions, InfrahubKind, PermissionDecision
from infrahub.core.initialization import create_branch
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus, SchemaChangeSource, SchemaChangeStatus
from infrahub.core.schema_change.factory import (
    build_schema_change_impact_repository,
    build_schema_change_repository,
)
from infrahub.core.schema_change.models import SchemaChange
from infrahub.core.schema_change.repository import StagedSchemaChangeState
from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
from infrahub.core.schema_change.staging.apply_state import StagedApplyStateReader
from infrahub.core.schema_change.staging.apply_write_blocker import StagedApplyWriteBlocker
from infrahub.core.timestamp import Timestamp
from infrahub.events.schema_change_action import SchemaChangeStagedEvent
from infrahub.lock import get_lock_cache_key
from infrahub.workflows.catalogue import SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE
from tests.adapters.cache import MemoryCache
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.adapters.workflow import ContextRecordingWorkflow
from tests.component.core.schema_change.helpers import pinned_apply_grace_period
from tests.helpers.permissions import define_permissions
from tests.helpers.schema_change import build_seeded_operations, read_schema_change_records
from tests.helpers.schema_load import build_operation_dropping_candidate_builder, schema_file
from tests.helpers.workflow_override import override_workflow
from tests.unit.core.schema_change.staging.helpers import SequencedStagedSchemaChangeReader, SteppingClock

if TYPE_CHECKING:
    from collections.abc import Iterator

    from fast_depends import Provider
    from fastapi.testclient import TestClient

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices

BRANCH_NAME = "staging"
UNPRIVILEGED_TOKEN = "unprivileged"
BRANCH_SCHEMA_OWNER_TOKEN = "branch-schema-owner"
NOT_STARTED_ERROR = "The calculation could not be started."
TASK_SERVER_ERROR = "The task server did not answer"
NO_OPERATION_ERROR = (
    f"The schema files change the schema of the branch {BRANCH_NAME}, but their changes gave no operation, so "
    "nothing was staged. This is an error in Infrahub, not in the schema files: please report it."
)
WIDGET = {
    "name": "Widget",
    "namespace": "Testing",
    "attributes": [{"name": "name", "kind": "Text", "unique": True}],
}
EMPTY_DIFF: dict[str, Any] = {"added": {}, "changed": {}, "removed": {}}
WIDGET_DIFF: dict[str, Any] = {
    "added": {"TestingWidget": {"added": {}, "changed": {}, "removed": {}}},
    "changed": {},
    "removed": {},
}
GADGET = {
    "name": "Gadget",
    "namespace": "Testing",
    "attributes": [{"name": "name", "kind": "Text", "unique": True}],
}
STOPPED_WORKER_ID = "task-worker-stopped"


@dataclass
class StagingApplication:
    """The running application, with the doubles that record the workflows it submits and the events it sends."""

    client: TestClient
    service: InfrahubServices
    workflow: ContextRecordingWorkflow
    events: MemoryInfrahubEvent

    def stage(self, *, branch_name: str, token: str, nodes: list[dict[str, Any]]) -> Any:
        """Stage one schema file that holds these definitions on a branch, and return the response."""
        return self.client.post(
            f"/api/schema/stage?branch={branch_name}",
            headers={"X-INFRAHUB-KEY": token},
            json={"schemas": [schema_file(*nodes)]},
        )

    def staged_events(self) -> list[tuple[str, str]]:
        """Return the branch and the schema change of each staging event that was sent."""
        return [
            (event.branch_name, event.schema_change_id)
            for event in self.events.events
            if isinstance(event, SchemaChangeStagedEvent)
        ]


@pytest.fixture
def application(
    client: TestClient, dependency_provider: Provider, authentication_base: Node
) -> Iterator[StagingApplication]:
    app = client.app
    assert isinstance(app, FastAPI)
    events = MemoryInfrahubEvent()

    async def get_recording_event_service() -> MemoryInfrahubEvent:
        return events

    app.dependency_overrides[get_staging_event_service] = get_recording_event_service
    try:
        with override_workflow(ContextRecordingWorkflow(), dependency_provider=dependency_provider) as workflow, client:
            service: InfrahubServices = app.state.service
            yield StagingApplication(client=client, service=service, workflow=workflow, events=events)
    finally:
        app.dependency_overrides.pop(get_staging_event_service, None)


@pytest.fixture
async def staging_branch(db: InfrahubDatabase, default_branch: Branch, authentication_base: Node) -> Branch:
    # A staging reloads a schema whose hash differs from the stored one, and the registered schemas are not stored.
    default_branch.update_schema_hash()
    await default_branch.save(db=db)
    branch = await create_branch(branch_name=BRANCH_NAME, db=db)
    registry.branch[branch.name] = branch
    return branch


async def test_stage_stores_the_schema_change_with_a_running_impact_submits_its_calculation_and_sends_one_event(
    db: InfrahubDatabase, staging_branch: Branch, application: StagingApplication, admin_headers: dict[str, str]
) -> None:
    response = application.stage(branch_name=BRANCH_NAME, token=admin_headers["X-INFRAHUB-KEY"], nodes=[WIDGET])

    assert response.status_code == 202
    body = response.json()
    [task_id] = application.workflow.task_ids
    schema_change_id = body["schema_change_id"]
    assert schema_change_id
    assert body == {"schema_change_id": schema_change_id, "task_id": task_id, "diff": WIDGET_DIFF, "warnings": []}
    impacts = await build_schema_change_impact_repository(db=db).get_schema_change_impacts(
        schema_change_ids=[schema_change_id]
    )
    impact = impacts[schema_change_id]
    assert impact.status == SchemaChangeImpactStatus.RUNNING
    assert impact.branch == BRANCH_NAME
    assert [(call["workflow"], call["parameters"]) for call in application.workflow.submit_calls] == [
        (SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE, {"branch_name": BRANCH_NAME, "impact_id": impact.uuid})
    ]
    assert application.staged_events() == [(BRANCH_NAME, schema_change_id)]
    assert not registry.schema.get_schema_branch(name=BRANCH_NAME).has(name="TestingWidget")


async def test_stage_on_the_default_branch_stores_the_schema_change_submits_its_calculation_and_sends_one_event(
    db: InfrahubDatabase, staging_branch: Branch, application: StagingApplication, admin_headers: dict[str, str]
) -> None:
    default_branch_name = registry.default_branch

    response = application.stage(branch_name=default_branch_name, token=admin_headers["X-INFRAHUB-KEY"], nodes=[WIDGET])

    assert response.status_code == 202
    body = response.json()
    [task_id] = application.workflow.task_ids
    schema_change_id = body["schema_change_id"]
    assert schema_change_id
    assert body == {"schema_change_id": schema_change_id, "task_id": task_id, "diff": WIDGET_DIFF, "warnings": []}
    impacts = await build_schema_change_impact_repository(db=db).get_schema_change_impacts(
        schema_change_ids=[schema_change_id]
    )
    impact = impacts[schema_change_id]
    assert impact.status == SchemaChangeImpactStatus.RUNNING
    assert impact.branch == default_branch_name
    assert [(call["workflow"], call["parameters"]) for call in application.workflow.submit_calls] == [
        (SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE, {"branch_name": default_branch_name, "impact_id": impact.uuid})
    ]
    assert application.staged_events() == [(default_branch_name, schema_change_id)]
    assert not registry.schema.get_schema_branch(name=default_branch_name).has(name="TestingWidget")


async def test_stage_whose_submission_raises_answers_without_a_task_and_leaves_the_impact_failed(
    db: InfrahubDatabase, staging_branch: Branch, application: StagingApplication, admin_headers: dict[str, str]
) -> None:
    application.workflow.failures.append(RuntimeError(TASK_SERVER_ERROR))

    response = application.stage(branch_name=BRANCH_NAME, token=admin_headers["X-INFRAHUB-KEY"], nodes=[WIDGET])

    assert response.status_code == 202
    body = response.json()
    schema_change_id = body["schema_change_id"]
    assert body == {"schema_change_id": schema_change_id, "task_id": None, "diff": WIDGET_DIFF, "warnings": []}
    impacts = await build_schema_change_impact_repository(db=db).get_schema_change_impacts(
        schema_change_ids=[schema_change_id]
    )
    impact = impacts[schema_change_id]
    assert (impact.status, impact.error) == (SchemaChangeImpactStatus.FAILED, NOT_STARTED_ERROR)
    assert application.staged_events() == [(BRANCH_NAME, schema_change_id)]
    assert application.workflow.submit_calls == []


async def test_stage_of_changes_that_give_no_operation_answers_422_and_stores_nothing(
    db: InfrahubDatabase,
    staging_branch: Branch,
    application: StagingApplication,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = application.client.app
    assert isinstance(app, FastAPI)
    monkeypatch.setitem(
        app.dependency_overrides, get_schema_candidate_builder, build_operation_dropping_candidate_builder
    )

    response = application.stage(branch_name=BRANCH_NAME, token=admin_headers["X-INFRAHUB-KEY"], nodes=[WIDGET])

    assert response.status_code == 422
    assert [error["message"] for error in response.json()["errors"]] == [NO_OPERATION_ERROR]
    assert await read_schema_change_records(db=db) == {}
    assert application.workflow.submit_calls == []
    assert application.staged_events() == []


async def test_stage_of_a_file_equal_to_the_branch_schema_answers_without_ids_and_keeps_the_staged_change(
    db: InfrahubDatabase, staging_branch: Branch, application: StagingApplication, admin_headers: dict[str, str]
) -> None:
    staged = application.stage(branch_name=BRANCH_NAME, token=admin_headers["X-INFRAHUB-KEY"], nodes=[WIDGET])
    assert staged.status_code == 202
    records = await read_schema_change_records(db=db)
    events = application.staged_events()
    submit_calls = list(application.workflow.submit_calls)

    response = application.stage(branch_name=BRANCH_NAME, token=admin_headers["X-INFRAHUB-KEY"], nodes=[])

    assert response.status_code == 202
    assert response.json() == {"schema_change_id": None, "task_id": None, "diff": EMPTY_DIFF, "warnings": []}
    assert await read_schema_change_records(db=db) == records
    assert application.staged_events() == events
    assert application.workflow.submit_calls == submit_calls


class Requester(StrEnum):
    ADMIN = "admin"
    UNPRIVILEGED = "unprivileged"
    """Holds no permission."""

    BRANCH_SCHEMA_OWNER = "branch-schema-owner"
    """Holds `manage_schema` only."""


class BranchState(StrEnum):
    OPEN = "open"
    MERGED = "merged"
    NEED_REBASE = "need-rebase"
    MERGING = "merging"


@dataclass(frozen=True)
class StageRefusal:
    name: str
    state: BranchState
    requester: Requester
    status_code: int
    message: str
    on_default_branch: bool = False


STAGE_REFUSALS: list[StageRefusal] = [
    StageRefusal(
        name="account-without-manage-schema",
        state=BranchState.OPEN,
        requester=Requester.UNPRIVILEGED,
        status_code=403,
        message="You are not allowed to manage the schema",
    ),
    StageRefusal(
        name="merged-branch",
        state=BranchState.MERGED,
        requester=Requester.ADMIN,
        status_code=422,
        message=f"Branch '{BRANCH_NAME}' has been merged and is read-only. No modifications are allowed.",
    ),
    StageRefusal(
        name="branch-that-needs-a-rebase",
        state=BranchState.NEED_REBASE,
        requester=Requester.ADMIN,
        status_code=422,
        message=f"Branch {BRANCH_NAME} must be rebased before any updates can be made",
    ),
    StageRefusal(
        name="branch-of-a-running-merge",
        state=BranchState.MERGING,
        requester=Requester.ADMIN,
        status_code=422,
        message=f"Branch '{BRANCH_NAME}' is being merged and is read-only. No modifications are allowed.",
    ),
    StageRefusal(
        name="default-branch-without-edit-default-branch",
        state=BranchState.OPEN,
        requester=Requester.BRANCH_SCHEMA_OWNER,
        status_code=403,
        message="You are not allowed to change data in the default branch",
        on_default_branch=True,
    ),
]


async def create_token(db: InfrahubDatabase, account: Node, token: str) -> str:
    token_node = await Node.init(db=db, schema=InfrahubKind.ACCOUNTTOKEN)
    await token_node.new(db=db, token=token, account=account)
    await token_node.save(db=db)
    return token


@pytest.fixture
async def tokens(db: InfrahubDatabase, first_account: Node, admin_headers: dict[str, str]) -> dict[Requester, str]:
    """The token of each requester; the account of the unprivileged one is in no group."""
    branch_schema_owner = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await branch_schema_owner.new(
        db=db, name=Requester.BRANCH_SCHEMA_OWNER.value, account_type="User", password="Staging-Password-123"
    )
    await branch_schema_owner.save(db=db)
    await define_permissions(
        account=branch_schema_owner,
        db=db,
        global_permissions=[
            GlobalPermission(action=GlobalPermissions.MANAGE_SCHEMA.value, decision=PermissionDecision.ALLOW_ALL.value)
        ],
        role_name=f"{Requester.BRANCH_SCHEMA_OWNER.value}-role",
        group_name=f"{Requester.BRANCH_SCHEMA_OWNER.value}-group",
    )
    return {
        Requester.ADMIN: admin_headers["X-INFRAHUB-KEY"],
        Requester.UNPRIVILEGED: await create_token(db=db, account=first_account, token=UNPRIVILEGED_TOKEN),
        Requester.BRANCH_SCHEMA_OWNER: await create_token(
            db=db, account=branch_schema_owner, token=BRANCH_SCHEMA_OWNER_TOKEN
        ),
    }


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in STAGE_REFUSALS])
async def test_stage_is_refused_and_stores_nothing(
    case: StageRefusal,
    db: InfrahubDatabase,
    staging_branch: Branch,
    tokens: dict[Requester, str],
    application: StagingApplication,
) -> None:
    portal = application.client.portal
    assert portal is not None
    merge_write_blocker = MergeWriteBlocker(cache=application.service.cache)
    match case.state:
        case BranchState.OPEN:
            pass
        case BranchState.MERGED | BranchState.NEED_REBASE:
            staging_branch.status = (
                BranchStatus.MERGED if case.state == BranchState.MERGED else BranchStatus.NEED_REBASE
            )
            await staging_branch.save(db=db)
        case BranchState.MERGING:
            portal.call(partial(merge_write_blocker.set, branch=BRANCH_NAME, state=MergeProtectionState.MERGING))

    try:
        response = application.stage(
            branch_name=registry.default_branch if case.on_default_branch else BRANCH_NAME,
            token=tokens[case.requester],
            nodes=[WIDGET],
        )
    finally:
        portal.call(merge_write_blocker.delete)

    assert response.status_code == case.status_code
    assert [error["message"] for error in response.json()["errors"]] == [case.message]
    assert await read_schema_change_records(db=db) == {}
    assert application.workflow.submit_calls == []
    assert application.staged_events() == []


APPLY_STOPPED = (
    f"An apply of the schema change staged on branch '{BRANCH_NAME}' stopped before it ended. "
    f"Run 'infrahub recover apply {BRANCH_NAME}' to roll it back."
)


@pytest.fixture
def apply_grace_period() -> Iterator[None]:
    with pinned_apply_grace_period():
        yield


@pytest.mark.usefixtures("apply_grace_period")
async def test_stage_is_refused_after_an_apply_stopped_and_keeps_the_staged_change(
    db: InfrahubDatabase,
    staging_branch: Branch,
    authentication_base: Node,
    application: StagingApplication,
    admin_headers: dict[str, str],
) -> None:
    portal = application.client.portal
    assert portal is not None
    repository = build_schema_change_repository(db=db)
    staged = await repository.stage_schema_change(
        branch=BRANCH_NAME,
        operations=build_seeded_operations(nbr_operations=2),
        at=Timestamp(),
        user_id=authentication_base.id,
    )
    assert staged is not None
    started_at = Timestamp().subtract(hours=1)
    assert await repository.start_staged_apply(
        schema_change_id=staged.schema_change_id,
        branch=BRANCH_NAME,
        at=started_at,
        branch_schema_changed_at=None,
        user_id=authentication_base.id,
    )
    lock_key = get_lock_cache_key(name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)
    portal.call(
        partial(application.service.cache.set, key=lock_key, value=f"{started_at.to_string()}::{STOPPED_WORKER_ID}")
    )
    before = await read_schema_change_records(db=db)

    try:
        response = application.stage(branch_name=BRANCH_NAME, token=admin_headers["X-INFRAHUB-KEY"], nodes=[GADGET])
    finally:
        portal.call(partial(application.service.cache.delete, key=lock_key))

    assert response.status_code == 422
    assert [error["message"] for error in response.json()["errors"]] == [APPLY_STOPPED]
    assert await read_schema_change_records(db=db) == before
    assert application.workflow.submit_calls == []
    assert application.staged_events() == []


NOW = Timestamp("2026-03-03T10:00:00.000000Z")
GRACE_PERIOD_SECONDS = 60
APPLY_RUNNING = f"An apply of the schema change staged on branch '{BRANCH_NAME}' is running."


def build_staged_with_a_running_apply(schema_change_id: str) -> StagedSchemaChangeState:
    return StagedSchemaChangeState(
        schema_change=SchemaChange(
            uuid=schema_change_id,
            branch=BRANCH_NAME,
            status=SchemaChangeStatus.STAGED,
            source=SchemaChangeSource.USER,
            summary="Add the widget",
            format_version=1,
            created_at=NOW.to_string(),
            created_by=STOPPED_WORKER_ID,
            updated_at=NOW.to_string(),
            updated_by=STOPPED_WORKER_ID,
        ),
        operations=(),
        running_apply_started_at=NOW,
    )


def install_apply_gate(
    application: StagingApplication, monkeypatch: pytest.MonkeyPatch, staged: list[StagedSchemaChangeState | None]
) -> None:
    """Make the staging read the state of the apply from the sequence, one item for each read."""
    gate = StagedApplyGate(
        schema_changes=SequencedStagedSchemaChangeReader(sequence=staged),
        apply_state_reader=StagedApplyStateReader(
            cache=MemoryCache(),
            write_blocker=StagedApplyWriteBlocker(cache=MemoryCache()),
            worker_liveness=StaticWorkerLiveness(active_worker_ids=set()),
            grace_period_seconds=GRACE_PERIOD_SECONDS,
        ),
        clock=SteppingClock(start=NOW, step_seconds=0),
    )
    app = application.client.app
    assert isinstance(app, FastAPI)
    monkeypatch.setitem(app.dependency_overrides, get_staged_apply_gate, lambda: gate)


async def test_stage_is_refused_for_an_apply_that_started_while_the_request_waited_for_the_schema_lock(
    db: InfrahubDatabase,
    staging_branch: Branch,
    application: StagingApplication,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_apply_gate(
        application=application,
        monkeypatch=monkeypatch,
        staged=[None, build_staged_with_a_running_apply(schema_change_id=str(staging_branch.uuid))],
    )

    response = application.stage(branch_name=BRANCH_NAME, token=admin_headers["X-INFRAHUB-KEY"], nodes=[WIDGET])

    assert response.status_code == 422
    assert [error["message"] for error in response.json()["errors"]] == [APPLY_RUNNING]
    assert await read_schema_change_records(db=db) == {}
    assert application.workflow.submit_calls == []
    assert application.staged_events() == []


async def test_stage_whose_statement_finds_a_running_apply_is_refused_and_keeps_the_staged_change(
    db: InfrahubDatabase,
    staging_branch: Branch,
    authentication_base: Node,
    application: StagingApplication,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = admin_headers["X-INFRAHUB-KEY"]
    staged = application.stage(branch_name=BRANCH_NAME, token=token, nodes=[WIDGET])
    assert staged.status_code == 202
    assert await build_schema_change_repository(db=db).start_staged_apply(
        schema_change_id=staged.json()["schema_change_id"],
        branch=BRANCH_NAME,
        at=Timestamp(),
        branch_schema_changed_at=None,
        user_id=authentication_base.id,
    )
    before = await read_schema_change_records(db=db)
    submitted_before = len(application.workflow.submit_calls)
    events_before = application.staged_events()
    install_apply_gate(application=application, monkeypatch=monkeypatch, staged=[None])

    response = application.stage(branch_name=BRANCH_NAME, token=token, nodes=[GADGET])

    assert response.status_code == 422
    assert [error["message"] for error in response.json()["errors"]] == [APPLY_RUNNING]
    assert await read_schema_change_records(db=db) == before
    assert len(application.workflow.submit_calls) == submitted_before
    assert application.staged_events() == events_before
