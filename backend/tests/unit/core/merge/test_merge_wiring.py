"""Which code of a merge names the calculation that combines the schemas of both branches in one pass."""

from __future__ import annotations

import ast
import inspect
import textwrap
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from prefect import Flow

from infrahub.core.branch import tasks as branch_tasks
from infrahub.core.merge import (
    before_merge_check,
    builder,
    conflict_gate,
    constraints,
    graph_merger,
    orchestrator,
    rollback_handler,
    schema_gate,
    schema_plan_builder,
    schema_step_applier,
)
from infrahub.graphql.mutations import tasks as mutation_tasks

if TYPE_CHECKING:
    from types import ModuleType

COMBINED_CALCULATION_NAMES = frozenset(
    {
        "MergeSchemaAnalyzer",
        "schema_analyzer",
        "get_candidate_schema",
        "get_3ways_diff_schema",
        "calculate_migrations",
        "calculate_validations",
        "calculate_source_validations",
        "has_schema_changes",
    }
)


def _named_in(source: str) -> set[str]:
    """Return each name, attribute, argument and imported name that the source holds."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(textwrap.dedent(source))):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.keyword):
            names.update([node.arg] if node.arg is not None else [])
        elif isinstance(node, ast.alias):
            names.add(node.name.rsplit(".", maxsplit=1)[-1])
    return names


def _function_source(module: ModuleType, name: str) -> str:
    """Return the source of a function of a module, read from the function that a flow wraps when it is a flow."""
    function = vars(module)[name]
    return inspect.getsource(function.fn if isinstance(function, Flow) else function)


@dataclass(frozen=True)
class MergeSourceCase:
    name: str
    module: ModuleType
    function: str | None
    """The one function to read, or none to read the module's code without its imports."""


MERGE_SOURCE_CASES: list[MergeSourceCase] = [
    MergeSourceCase(name="graph_merger", module=graph_merger, function=None),
    MergeSourceCase(name="orchestrator", module=orchestrator, function=None),
    MergeSourceCase(name="rollback_handler", module=rollback_handler, function=None),
    MergeSourceCase(name="schema_gate", module=schema_gate, function=None),
    MergeSourceCase(name="schema_step_applier", module=schema_step_applier, function=None),
    MergeSourceCase(name="schema_plan_builder", module=schema_plan_builder, function=None),
    MergeSourceCase(name="before_merge_check", module=before_merge_check, function=None),
    MergeSourceCase(name="conflict_gate", module=conflict_gate, function=None),
    MergeSourceCase(name="merge_constraint_validator", module=constraints, function="MergeConstraintValidator"),
    MergeSourceCase(name="orchestrator_builder", module=builder, function="build_branch_merge_orchestrator"),
    MergeSourceCase(name="merge_flow", module=branch_tasks, function="merge_branch"),
    MergeSourceCase(name="merge_flow_body", module=branch_tasks, function="_do_merge_branch"),
    MergeSourceCase(name="merge_mutation_flow", module=mutation_tasks, function="merge_branch_mutation"),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in MERGE_SOURCE_CASES])
def test_code_of_a_merge_does_not_name_the_combined_schema_calculation(case: MergeSourceCase) -> None:
    source = inspect.getsource(case.module) if case.function is None else _function_source(case.module, case.function)

    assert _named_in(source) & COMBINED_CALCULATION_NAMES == set()


def test_rebase_flow_names_the_combined_schema_calculation() -> None:
    """The names that the merge must not hold are the ones that the rebase still calls."""
    names = _named_in(_function_source(branch_tasks, "rebase_branch"))

    assert names & COMBINED_CALCULATION_NAMES == {
        "MergeSchemaAnalyzer",
        "schema_analyzer",
        "get_candidate_schema",
        "calculate_migrations",
        "calculate_validations",
        "calculate_source_validations",
    }
