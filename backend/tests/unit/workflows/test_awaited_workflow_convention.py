from __future__ import annotations

import ast
import importlib
from dataclasses import dataclass
from pathlib import Path

import pytest

import infrahub
from infrahub.workflows.catalogue import REQUEST_GENERATOR_DEFINITION_RUN
from infrahub.workflows.models import WorkflowDefinition

_PACKAGE_ROOT = Path(infrahub.__file__).parent


@dataclass(frozen=True, order=True)
class AwaitedCall:
    module: str
    workflow_argument: str


# The workflows that a call can receive when it passes a variable, which the source alone does not show.
_WORKFLOWS_PASSED_BY_VARIABLE: dict[AwaitedCall, tuple[WorkflowDefinition, ...]] = {
    AwaitedCall(module="infrahub.core.merge.regeneration_dispatcher", workflow_argument="entry.workflow"): (
        REQUEST_GENERATOR_DEFINITION_RUN,
    ),
}


def _workflow_argument(call: ast.Call) -> str:
    for keyword in call.keywords:
        if keyword.arg == "workflow":
            return ast.unparse(keyword.value)
    return ast.unparse(call)


def _awaited_calls() -> list[AwaitedCall]:
    calls: set[AwaitedCall] = set()
    for path in _PACKAGE_ROOT.rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        if "execute_workflow" not in source:
            continue
        module = ".".join(("infrahub", *path.relative_to(_PACKAGE_ROOT).with_suffix("").parts))
        for node in ast.walk(ast.parse(source)):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "execute_workflow"
            ):
                calls.add(AwaitedCall(module=module, workflow_argument=_workflow_argument(node)))
    return sorted(calls)


def _named_workflow(call: AwaitedCall) -> WorkflowDefinition | None:
    workflow = getattr(importlib.import_module(call.module), call.workflow_argument, None)
    return workflow if isinstance(workflow, WorkflowDefinition) else None


@pytest.mark.parametrize(
    "call", [pytest.param(call, id=f"{call.module}:{call.workflow_argument}") for call in _awaited_calls()]
)
def test_awaited_workflow_persists_its_result(call: AwaitedCall) -> None:
    """A caller that waits for a workflow reads its result from another process, so the flow must persist it."""
    named_workflow = _named_workflow(call)
    workflows = (named_workflow,) if named_workflow else _WORKFLOWS_PASSED_BY_VARIABLE.get(call, ())

    assert workflows, f"List the workflows that {call.workflow_argument!r} can hold in {call.module}"
    not_persisted = [workflow.name for workflow in workflows if workflow.load_function().persist_result is not True]
    assert not_persisted == [], "Set persist_result=True on the flow of each awaited workflow"


def test_workflows_passed_by_variable_match_the_source() -> None:
    passed_by_variable = {call for call in _awaited_calls() if _named_workflow(call) is None}

    assert passed_by_variable == set(_WORKFLOWS_PASSED_BY_VARIABLE)
