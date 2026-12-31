from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from attrs import Factory, define
from prefect.client.schemas.objects import StateType

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.components import ComponentType
from infrahub.computed_attribute.tasks import computed_attribute_setup_jinja2, computed_attribute_setup_python
from infrahub.context import InfrahubContext
from infrahub.display_labels.tasks import display_labels_setup_jinja2
from infrahub.events import BranchDeletedEvent
from infrahub.hfid.tasks import hfid_setup
from infrahub.profiles.tasks import profile_refresh_setup
from infrahub.services.component import InfrahubComponent, WorkerInfo
from infrahub.workers.dependencies import build_component, build_database
from infrahub.workflows.catalogue import (
    DISPLAY_LABELS_PROCESS_JINJA2,
    HFID_PROCESS,
    INFRAHUB_WORKER_POOL,
    PROFILE_REFRESH_PROCESS,
)
from infrahub.workflows.initialization import setup_worker_pools
from tests.adapters.message_bus import BusRecorder
from tests.helpers.dependency_override import override_dependency

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Awaitable, Callable

    from fast_depends import Provider
    from prefect import State
    from prefect.client.orchestration import PrefectClient

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder


@define(kw_only=True)
class ComponentRecorder(InfrahubComponent):
    """A component that records the branches whose schema hash is read from the workers."""

    schema_hash_reads: list[str] = Factory(list)

    async def list_workers(self, branch: str, schema_hash: bool) -> list[WorkerInfo]:
        if schema_hash:
            self.schema_hash_reads.append(branch)
        return await super().list_workers(branch=branch, schema_hash=schema_hash)


@dataclass
class SetupFlowCase:
    name: str
    flow: Callable[..., Awaitable[State[Any]]]


SETUP_FLOW_CASES = [
    SetupFlowCase(name="hfid_setup", flow=hfid_setup),
    SetupFlowCase(name="display_labels_setup_jinja2", flow=display_labels_setup_jinja2),
    SetupFlowCase(name="profile_refresh_setup", flow=profile_refresh_setup),
    SetupFlowCase(name="computed_attribute_setup_jinja2", flow=computed_attribute_setup_jinja2),
    SetupFlowCase(name="computed_attribute_setup_python", flow=computed_attribute_setup_python),
]


@pytest.fixture
async def flow_dependencies(
    db: InfrahubDatabase, dependency_provider: Provider, memory_cache: MemoryCache, prefect_client: PrefectClient
) -> AsyncGenerator[ComponentRecorder]:
    await setup_worker_pools(client=prefect_client)
    # The automations of the core schema start these workflows.
    for workflow in (HFID_PROCESS, DISPLAY_LABELS_PROCESS_JINJA2, PROFILE_REFRESH_PROCESS):
        await workflow.save(client=prefect_client, work_pool=INFRAHUB_WORKER_POOL)
    component = ComponentRecorder(
        cache=memory_cache, db=db, message_bus=BusRecorder(), component_type=ComponentType.GIT_AGENT
    )
    # A flow that finds no active worker waits for its whole time limit.
    await component.refresh_heartbeat()
    with (
        override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider),  # noqa: ARG005
        override_dependency(build_component, lambda: component, dependency_provider=dependency_provider),
    ):
        yield component


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in SETUP_FLOW_CASES])
async def test_setup_flow_neither_tags_its_run_with_the_deleted_branch_nor_waits_for_its_schema(
    case: SetupFlowCase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    flow_dependencies: ComponentRecorder,
    workflow_recorder: WorkflowRecorder,
    prefect_client: PrefectClient,
) -> None:
    """The run can settle after the purge, and its tag would list it under a branch re-created with the same name."""
    context = InfrahubContext.init(
        branch=default_branch, account=AccountSession(account_id=str(uuid4()), auth_type=AuthType.NONE)
    ).to_event_context()

    state = await case.flow(
        context=context, branch_name="deleted-branch", event_name=BranchDeletedEvent.event_name, return_state=True
    )

    assert state.type == StateType.COMPLETED
    assert state.state_details.flow_run_id is not None
    flow_run = await prefect_client.read_flow_run(state.state_details.flow_run_id)
    assert flow_run.tags == []
    assert "deleted-branch" not in flow_dependencies.schema_hash_reads
