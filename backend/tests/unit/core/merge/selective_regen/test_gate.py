from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest

from infrahub.core.merge.selective_regen.gate import DefinitionGate
from infrahub.core.merge.selective_regen.models import GateResult
from infrahub.generators.models import ProposedChangeGeneratorDefinition
from infrahub.message_bus.types import ProposedChangeArtifactDefinition
from tests.helpers.diff_summary import node_diff

if TYPE_CHECKING:
    from infrahub_sdk.diff import NodeDiff

TARGET_BRANCH = "main"
DEFINITION_ID = "definition-1"
QUERY_ID = "query-1"
GROUP_ID = "group-1"


def _node_diff(*, node_id: str) -> NodeDiff:
    return node_diff(node_id=node_id, kind="TestDevice", branch=TARGET_BRANCH)


def _generator_definition() -> ProposedChangeGeneratorDefinition:
    return ProposedChangeGeneratorDefinition(
        definition_id=DEFINITION_ID,
        definition_name="gen-def",
        query_name="gen-query",
        query_id=QUERY_ID,
        query_payload="query { TestDevice { edges { node { id } } } }",
        repository_id="repo-1",
        convert_query_response=False,
        class_name="MyGenerator",
        file_path="generators/my_generator.py",
        group_id=GROUP_ID,
        parameters={},
        execute_in_proposed_change=True,
        execute_after_merge=True,
    )


def _artifact_definition() -> ProposedChangeArtifactDefinition:
    return ProposedChangeArtifactDefinition(
        definition_id=DEFINITION_ID,
        definition_name="art-def",
        artifact_name="my-artifact",
        query_name="art-query",
        query_id=QUERY_ID,
        query_payload="query { TestDevice { edges { node { id } } } }",
        repository_id="repo-1",
        transform_kind="CoreTransformJinja2",
        content_type="text/plain",
        timeout=30,
    )


@dataclass(frozen=True, kw_only=True)
class GateCase:
    name: str
    is_artifact: bool = False
    read_kinds: list[str] = field(default_factory=lambda: ["TestDevice"])
    modified_kinds: list[str] = field(default_factory=list)
    diff_node_ids: list[str] = field(default_factory=list)
    group_id: str | None = GROUP_ID
    expected: GateResult


GATE_CASES = [
    GateCase(
        name="no_signal_is_not_selected",
        expected=GateResult(regenerate_all_members=False, selected=False),
    ),
    GateCase(
        name="query_change_manages_whole_branch",
        diff_node_ids=[QUERY_ID],
        expected=GateResult(regenerate_all_members=True, selected=True),
    ),
    GateCase(
        name="definition_change_manages_whole_branch",
        diff_node_ids=[DEFINITION_ID],
        expected=GateResult(regenerate_all_members=True, selected=True),
    ),
    GateCase(
        name="modified_kind_selects_without_managing_branch",
        modified_kinds=["TestDevice"],
        expected=GateResult(regenerate_all_members=False, selected=True),
    ),
    GateCase(
        name="group_membership_selects_without_managing_branch",
        diff_node_ids=[GROUP_ID],
        expected=GateResult(regenerate_all_members=False, selected=True),
    ),
    GateCase(
        name="without_target_group_the_group_node_in_the_diff_does_not_select",
        diff_node_ids=[GROUP_ID],
        group_id=None,
        expected=GateResult(regenerate_all_members=False, selected=False),
    ),
    GateCase(
        name="without_target_group_a_modified_kind_selects",
        modified_kinds=["TestDevice"],
        group_id=None,
        expected=GateResult(regenerate_all_members=False, selected=True),
    ),
    GateCase(
        name="unrelated_node_in_diff_is_not_selected",
        diff_node_ids=["unrelated-node"],
        expected=GateResult(regenerate_all_members=False, selected=False),
    ),
    GateCase(
        name="artifact_does_not_match_profile_kind_without_widening",
        is_artifact=True,
        modified_kinds=["ProfileTestDevice"],
        expected=GateResult(regenerate_all_members=False, selected=False),
    ),
    GateCase(
        name="generator_does_not_match_profile_kind_without_widening",
        is_artifact=False,
        modified_kinds=["ProfileTestDevice"],
        expected=GateResult(regenerate_all_members=False, selected=False),
    ),
    GateCase(
        name="widened_profile_base_kind_selects_artifact",
        is_artifact=True,
        modified_kinds=["ProfileTestDevice", "TestDevice"],
        expected=GateResult(regenerate_all_members=False, selected=True),
    ),
    GateCase(
        name="widened_profile_base_kind_selects_generator",
        is_artifact=False,
        modified_kinds=["ProfileTestDevice", "TestDevice"],
        expected=GateResult(regenerate_all_members=False, selected=True),
    ),
]


@pytest.mark.parametrize("case", GATE_CASES, ids=lambda case: case.name)
def test_definition_gate_evaluate(case: GateCase) -> None:
    definition = _artifact_definition() if case.is_artifact else _generator_definition()
    gate = DefinitionGate(log=logging.getLogger("test_definition_gate"))

    result = gate.evaluate(
        definition=definition,
        diff_summary=[_node_diff(node_id=node_id) for node_id in case.diff_node_ids],
        modified_kinds=case.modified_kinds,
        read_kinds=case.read_kinds,
        group_id=case.group_id,
    )

    assert result == case.expected
