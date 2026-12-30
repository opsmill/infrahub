from __future__ import annotations

from collections import Counter

import pytest

from infrahub.constants.environment import INSTALLATION_TYPE
from infrahub.workers.dependencies import get_installation_type
from infrahub.workers.utils import with_opt_in_result_persistence
from infrahub.workflows import catalogue
from infrahub.workflows.catalogue import GIT_REPOSITORY_WARM_UP, get_workflows
from infrahub.workflows.constants import TAG_NAMESPACE, WorkflowPriority
from infrahub.workflows.models import WorkflowDefinition


@pytest.mark.parametrize("workflow", [pytest.param(workflow, id=workflow.name) for workflow in get_workflows()])
def test_workflow_definition(workflow: WorkflowDefinition) -> None:
    """Validate that we can import the function for each workflow."""
    workflow.load_function()


@pytest.mark.parametrize("workflow", [pytest.param(workflow, id=workflow.name) for workflow in get_workflows()])
def test_workflow_definition_matches(workflow: WorkflowDefinition) -> None:
    """Validate that the name of the workflow matches the name of the flow."""
    flow = workflow.load_function()
    assert hasattr(flow, "name")
    assert workflow.name == flow.name


@pytest.mark.parametrize("workflow", [pytest.param(workflow, id=workflow.name) for workflow in get_workflows()])
def test_workflow_definition_default_priority(workflow: WorkflowDefinition) -> None:
    """Validate that each workflow carries a valid default priority."""
    assert isinstance(workflow.default_priority, WorkflowPriority)


@pytest.mark.parametrize(
    "workflow",
    [pytest.param(workflow, id=workflow.name) for workflow in get_workflows() if workflow.cron == "* * * * *"],
)
def test_every_minute_workflow_does_not_persist_result(workflow: WorkflowDefinition) -> None:
    """Validate that a workflow scheduled every minute does not store a result for each run."""
    assert with_opt_in_result_persistence(workflow.load_function()).persist_result is False


def test_workflow_definition_flow_names() -> None:
    """Validate that each workflow has a unique name defined."""
    flow_names = [workflow.name for workflow in get_workflows()]
    name_counter = Counter(flow_names)
    duplicates = [name for name, count in name_counter.items() if count > 1]
    assert not duplicates, f"Duplicate flow names found: {', '.join(duplicates)}"


def test_the_warm_up_workflow_stays_out_of_the_task_list() -> None:
    """A read triggers it, not a person, and every task query filters on the namespace tag."""
    assert TAG_NAMESPACE not in GIT_REPOSITORY_WARM_UP.get_tags()


def test_workflows_sorted() -> None:
    """Only test that workflows are defined in an alphabetical way for developer comfort."""
    if get_installation_type() != INSTALLATION_TYPE:
        return

    catalogue_attrs = [getattr(catalogue, name) for name in dir(catalogue)]
    ordered_workflows = [
        catalogue_attr for catalogue_attr in catalogue_attrs if isinstance(catalogue_attr, WorkflowDefinition)
    ]
    assert ordered_workflows == get_workflows(), "The list of workflows isn't sorted alphabetically"
