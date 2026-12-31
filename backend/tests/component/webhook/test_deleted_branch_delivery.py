from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import uuid4

import httpx
import pytest
import ujson
from infrahub_sdk import Config, InfrahubClient
from prefect.client.schemas.filters import FlowFilter, FlowFilterName
from prefect.client.schemas.objects import State, StateType
from prefect.flow_engine import run_flow_async

from infrahub.branch.tasks import purge_deleted_branch_tasks
from infrahub.core.constants import InfrahubKind
from infrahub.events import BranchCreatedEvent, BranchDeletedEvent
from infrahub.services import InfrahubServices
from infrahub.webhook.constants import CACHE_KEY_PREFIX
from infrahub.webhook.models import CustomWebhook
from infrahub.webhook.tasks.process import webhook_process, webhook_send
from infrahub.workers.dependencies import build_client, build_http_service
from infrahub.workflows.catalogue import WEBHOOK_SEND
from tests.adapters.http import MemoryHTTP
from tests.helpers.dependency_override import override_dependency
from tests.helpers.graphql import graphql_mutation

if TYPE_CHECKING:
    from collections.abc import Generator

    from fast_depends import Provider
    from prefect.client.orchestration import PrefectClient
    from prefect.client.schemas.objects import FlowRun

    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder

TARGET_URL = "https://deleted-branch.example.test/hook"
RETRY = """
mutation Retry($id: String!) {
    InfrahubTaskRetry(data: { id: $id }) {
        ok
    }
}
"""


@pytest.fixture
def webhook_id(memory_cache: MemoryCache, dependency_provider: Provider) -> Generator[str]:
    """Return the ID of a webhook whose configuration is cached and whose target accepts every delivery."""
    webhook_id = str(uuid4())
    webhook = CustomWebhook(name="branch-events", url=TARGET_URL, event_type="all", validate_certificates=False)
    memory_cache.storage[f"{CACHE_KEY_PREFIX}:{webhook_id}"] = ujson.dumps(webhook.to_cache())
    http = MemoryHTTP()
    http.add_post_response(
        url=TARGET_URL,
        response=httpx.Response(request=httpx.Request(method="POST", url=TARGET_URL), status_code=200),
    )
    client = InfrahubClient(config=Config(address="http://unused.example.test"))
    with (
        override_dependency(build_http_service, lambda: http, dependency_provider=dependency_provider),
        override_dependency(build_client, lambda: client, dependency_provider=dependency_provider),
    ):
        yield webhook_id


async def _deliver(client: PrefectClient, webhook_id: str, event_type: str, branch_name: str) -> FlowRun:
    """Process the event for the webhook and return the run of its delivery."""
    await webhook_process(
        webhook_id=webhook_id,
        webhook_name="branch-events",
        webhook_kind=InfrahubKind.CUSTOMWEBHOOK,
        event_id=str(uuid4()),
        event_type=event_type,
        event_occured_at="2026-01-05T08:00:00Z",
        event_payload={"data": {"branch_name": branch_name}},
        branch_name=branch_name,
    )
    runs = await client.read_flow_runs(flow_filter=FlowFilter(name=FlowFilterName(any_=[WEBHOOK_SEND.name])))
    return next(run for run in runs if run.parameters["webhook_id"] == webhook_id)


@dataclass
class DeliveryTagCase:
    name: str
    event_type: str
    branch_tag: str


DELIVERY_TAG_CASES = [
    DeliveryTagCase(name="branch_created", event_type=BranchCreatedEvent.event_name, branch_tag="branch"),
    DeliveryTagCase(name="branch_deleted", event_type=BranchDeletedEvent.event_name, branch_tag="deleted-branch"),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in DELIVERY_TAG_CASES])
async def test_delivery_carries_the_tag_of_its_branch(
    case: DeliveryTagCase, webhook_id: str, prefect_client: PrefectClient
) -> None:
    """The purge of a deleted branch skips the delivery of the deletion, because that run starts after it."""
    branch_name = f"delivery-{uuid4().hex[:8]}"

    delivery = await _deliver(prefect_client, webhook_id, event_type=case.event_type, branch_name=branch_name)

    assert delivery.state_type == StateType.COMPLETED
    assert sorted(delivery.tags) == sorted(
        ["infrahub.app", f"infrahub.app/node/{webhook_id}", f"infrahub.app/{case.branch_tag}/{branch_name}"]
    )


async def test_retried_delivery_of_a_deleted_branch_keeps_the_deleted_branch_tag(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    default_permission_backend: None,
    session_admin: AccountSession,
    webhook_id: str,
    workflow_recorder: WorkflowRecorder,
    prefect_client: PrefectClient,
) -> None:
    """A branch re-created with the same name never lists the retry."""
    branch_name = f"retried-delivery-{uuid4().hex[:8]}"
    delivery = await _deliver(
        prefect_client, webhook_id, event_type=BranchCreatedEvent.event_name, branch_name=branch_name
    )
    await purge_deleted_branch_tasks(branch_name=branch_name)

    result = await graphql_mutation(
        query=RETRY,
        db=db,
        service=await InfrahubServices.new(database=db, workflow=workflow_recorder),
        branch=default_branch,
        variables={"id": str(delivery.id)},
        account_session=session_admin,
    )

    assert result.errors is None
    [submission] = workflow_recorder.get_submit_calls_for(WEBHOOK_SEND)
    retry = await prefect_client.create_flow_run(
        flow=webhook_send,
        parameters=submission["parameters"],
        tags=submission["tags"],
        state=State(type=StateType.PENDING),
    )
    await run_flow_async(webhook_send, flow_run=retry, parameters=submission["parameters"])
    assert sorted((await prefect_client.read_flow_run(retry.id)).tags) == sorted(
        ["infrahub.app", f"infrahub.app/node/{webhook_id}", f"infrahub.app/deleted-branch/{branch_name}"]
    )
