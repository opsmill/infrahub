from typing import Any

from prefect import flow

from infrahub.events.models import EventBranchContext, EventContext
from infrahub.profiles.tasks import objects_profiles_refresh_multiple
from infrahub.services.adapters.workflow.priority import prepare_dispatch
from infrahub.workers.utils import inject_context_parameter, with_opt_in_result_persistence
from infrahub.workflows.catalogue import PROFILE_REFRESH_MULTIPLE
from infrahub.workflows.constants import WorkflowPriority


@flow
async def flow_with_optional_context(name: str, context: EventContext | None = None) -> None: ...


def build_event_context() -> EventContext:
    return EventContext(branch=EventBranchContext(name="main"), account_id="account-a")


def test_inject_context_parameter_stamps_a_string_optional_annotation() -> None:
    """A flow module with postponed annotations declares the parameter as the string ``EventContext | None``."""
    context = build_event_context()
    parameters: dict[str, Any] = {"branch_name": "main", "node_ids": ["node-a"], "context": context}
    dispatch_context, _ = prepare_dispatch(workflow=PROFILE_REFRESH_MULTIPLE, context=context, priority=None)

    inject_context_parameter(func=objects_profiles_refresh_multiple, parameters=parameters, context=dispatch_context)

    assert parameters == {
        "branch_name": "main",
        "node_ids": ["node-a"],
        "context": context.model_copy(update={"priority": WorkflowPriority.LOW}),
    }


def test_inject_context_parameter_fills_an_evaluated_optional_annotation() -> None:
    context = build_event_context()
    parameters: dict[str, Any] = {"name": "repo-a"}

    inject_context_parameter(func=flow_with_optional_context, parameters=parameters, context=context)

    assert parameters == {"name": "repo-a", "context": context}


@flow(name="unit-flow-persistence-unset")
async def flow_persistence_unset() -> None:
    pass


@flow(name="unit-flow-persisting", persist_result=True)
async def flow_persisting() -> None:
    pass


@flow(name="unit-flow-not-persisting", persist_result=False)
async def flow_not_persisting() -> None:
    pass


def test_flow_leaving_persistence_unset_runs_without_persisting() -> None:
    flow_func = with_opt_in_result_persistence(flow_persistence_unset)

    assert flow_func.persist_result is False
    assert flow_func.name == "unit-flow-persistence-unset"
    assert flow_persistence_unset.persist_result is None


def test_flow_setting_persistence_is_returned_unchanged() -> None:
    assert with_opt_in_result_persistence(flow_persisting) is flow_persisting
    assert with_opt_in_result_persistence(flow_not_persisting) is flow_not_persisting


def test_the_same_flow_is_returned_on_every_call() -> None:
    assert with_opt_in_result_persistence(flow_persistence_unset) is with_opt_in_result_persistence(
        flow_persistence_unset
    )
