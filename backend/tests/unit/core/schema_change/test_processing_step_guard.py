from __future__ import annotations

import ast
import inspect
import textwrap
from dataclasses import dataclass

from infrahub.core.schema.schema_branch import SchemaBranch

PROCESSING_PHASES = ("process_pre_validation", "process_validate", "process_post_validation")
DERIVATION_RECORDS_RETURN_TYPE = "list[SchemaDerivation]"

STEPS_THAT_DERIVE_NOTHING = frozenset(
    {
        "DisplayLabelValidator().check",
        "_reconcile_legacy_attribute_parameters",
        "add_groups",
        "generate_identifiers",
        "generate_weight",
        "manage_profile_relationships",
        "manage_profile_schemas",
        "process_attributes_state",
        "process_branch_support",
        "process_dropdown_choices_state",
        "process_dropdowns",
        "process_labels",
        "process_nodes_state",
        "process_relationships",
        "process_relationships_state",
        "register_human_friendly_id",
        "validate_attribute_parameters",
        "validate_computed_attributes",
        "validate_count_against_cardinality",
        "validate_default_filters",
        "validate_default_values",
        "validate_human_friendly_id",
        "validate_identifiers",
        "validate_inherited_relationships_fields",
        "validate_kinds",
        "validate_names",
        "validate_order_by",
        "validate_parent_component",
        "validate_python_keywords",
        "validate_required_relationships",
        "validate_restricted_namespaces_from_generic",
        "validate_uniqueness_constraints",
        "validator.check",
    }
)
"""The steps that write no value calculated from another value of the schema that has a migration or a validation, or
that another step reads to calculate one.

A step is named as the processing phase calls it, without `self.` for a method of the schema.
"""


@dataclass(frozen=True)
class ProcessingStep:
    phase: str
    line: int
    """The line of the call in the module of the schema."""

    name: str
    return_type: str | None
    """The return annotation of a method of the schema; not set for a step that is not one."""


def _schema_branch_methods() -> dict[str, ast.FunctionDef]:
    module = ast.parse(textwrap.dedent(inspect.getsource(SchemaBranch)))
    [class_def] = module.body
    if not isinstance(class_def, ast.ClassDef):
        raise TypeError(f"the source of {SchemaBranch.__name__} is not a class")
    return {node.name: node for node in class_def.body if isinstance(node, ast.FunctionDef)}


def _is_self(node: ast.expr) -> bool:
    return isinstance(node, ast.Name) and node.id == "self"


def _called_steps() -> list[ProcessingStep]:
    # A step is a call that can write the schema: a method of the schema, or a call that receives the schema.
    methods = _schema_branch_methods()
    _, first_line = inspect.getsourcelines(SchemaBranch)
    steps: list[ProcessingStep] = []
    for phase in PROCESSING_PHASES:
        for node in ast.walk(methods[phase]):
            if not isinstance(node, ast.Call):
                continue
            line = first_line + node.lineno - 1
            if isinstance(node.func, ast.Attribute) and _is_self(node.func.value):
                method = methods.get(node.func.attr)
                returns = method.returns if method is not None else None
                steps.append(
                    ProcessingStep(
                        phase=phase,
                        line=line,
                        name=node.func.attr,
                        return_type=ast.unparse(returns) if returns is not None else None,
                    )
                )
            elif any(_is_self(argument) for argument in [*node.args, *(keyword.value for keyword in node.keywords)]):
                steps.append(ProcessingStep(phase=phase, line=line, name=ast.unparse(node.func), return_type=None))
    return sorted(steps, key=lambda step: step.line)


def test_every_step_of_processing_returns_its_derivation_records_unless_it_derives_nothing() -> None:
    assert [
        step
        for step in _called_steps()
        if step.return_type != DERIVATION_RECORDS_RETURN_TYPE and step.name not in STEPS_THAT_DERIVE_NOTHING
    ] == []


def test_every_step_listed_as_deriving_nothing_is_a_step_of_processing_that_returns_no_record() -> None:
    steps_without_records = {
        step.name for step in _called_steps() if step.return_type != DERIVATION_RECORDS_RETURN_TYPE
    }

    assert sorted(STEPS_THAT_DERIVE_NOTHING - steps_without_records) == []
