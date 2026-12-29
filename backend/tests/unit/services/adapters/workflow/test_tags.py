from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.artifacts.models import CheckArtifactCreate
from infrahub.git.models import RequestArtifactGenerate, UserCheckData
from infrahub.groups.models import RequestGraphQLQueryGroupUpdate
from infrahub.proposed_change.models import RunGeneratorAsCheckModel
from infrahub.services.adapters.workflow.tags import resolve_tags
from infrahub.tasks.dummy import DummyInput
from infrahub.transformations.models import TransformJinjaTemplateData, TransformPythonData

if TYPE_CHECKING:
    from pydantic import BaseModel

BRANCH_TAG = "infrahub.app/branch/feature"
NODE_TAG = "infrahub.app/node/node-1"


@dataclass
class ModelTagsTestCase:
    name: str
    model_type: type[BaseModel]
    fields: dict[str, Any]
    expected: list[str]


MODEL_TAGS_TEST_CASES = [
    ModelTagsTestCase(
        name="graphql_query_group_update",
        model_type=RequestGraphQLQueryGroupUpdate,
        fields={"branch": "feature", "subscribers": ["node-1"]},
        expected=[BRANCH_TAG, NODE_TAG],
    ),
    ModelTagsTestCase(
        name="artifact_generate",
        model_type=RequestArtifactGenerate,
        fields={"branch_name": "feature", "target_id": "node-1"},
        expected=[BRANCH_TAG, NODE_TAG],
    ),
    ModelTagsTestCase(
        name="artifact_check",
        model_type=CheckArtifactCreate,
        fields={"branch_name": "feature", "target_id": "node-1"},
        expected=[BRANCH_TAG, NODE_TAG],
    ),
    ModelTagsTestCase(
        name="generator_check",
        model_type=RunGeneratorAsCheckModel,
        fields={"branch_name": "feature", "proposed_change": "node-1", "target_id": "node-2"},
        expected=[BRANCH_TAG, NODE_TAG],
    ),
    ModelTagsTestCase(
        name="user_check",
        model_type=UserCheckData,
        fields={"branch_name": "feature", "proposed_change": "node-1"},
        expected=[BRANCH_TAG, NODE_TAG],
    ),
    ModelTagsTestCase(
        name="python_transform",
        model_type=TransformPythonData,
        fields={"branch": "feature"},
        expected=[BRANCH_TAG],
    ),
    ModelTagsTestCase(
        name="jinja2_transform",
        model_type=TransformJinjaTemplateData,
        fields={"branch": "feature"},
        expected=[BRANCH_TAG],
    ),
    ModelTagsTestCase(
        name="model_without_tags",
        model_type=DummyInput,
        fields={"firstname": "John", "lastname": "Doe"},
        expected=[],
    ),
]


@pytest.mark.parametrize("case", MODEL_TAGS_TEST_CASES, ids=lambda case: case.name)
def test_a_run_takes_the_tags_of_the_model_it_is_created_with(case: ModelTagsTestCase) -> None:
    model = case.model_type.model_construct(**case.fields)

    assert resolve_tags(tags=None, parameters={"model": model}) == case.expected


def test_explicit_tags_are_combined_with_the_tags_of_the_model() -> None:
    model = RequestGraphQLQueryGroupUpdate(
        branch="feature", query_name="query01", query_id="query-id", related_node_ids=[], subscribers=[], params={}
    )

    resolved = resolve_tags(tags=["custom", BRANCH_TAG], parameters={"model": model, "node_id": "node-1"})

    assert resolved == ["custom", BRANCH_TAG]


def test_explicit_tags_are_kept_when_no_parameter_provides_tags() -> None:
    assert resolve_tags(tags=["custom"], parameters={"node_id": "node-1"}) == ["custom"]
