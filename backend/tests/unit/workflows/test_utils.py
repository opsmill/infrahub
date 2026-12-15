from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.workflows.utils import workflow_type_tags


@dataclass
class WorkflowTypeTagsTestCase:
    name: str
    run_tags: list[str]
    expected: list[str]


WORKFLOW_TYPE_TAGS_TEST_CASES = [
    WorkflowTypeTagsTestCase(
        name="keeps_only_the_workflow_type_tag",
        run_tags=["infrahub.app", "infrahub.app/workflow-type/internal", "infrahub.app/branch/main"],
        expected=["infrahub.app/workflow-type/internal"],
    ),
    WorkflowTypeTagsTestCase(
        name="no_workflow_type_tag",
        run_tags=["infrahub.app", "infrahub.app/branch/main"],
        expected=[],
    ),
    WorkflowTypeTagsTestCase(
        name="no_tags",
        run_tags=[],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", WORKFLOW_TYPE_TAGS_TEST_CASES, ids=lambda test_case: test_case.name)
def test_workflow_type_tags(test_case: WorkflowTypeTagsTestCase) -> None:
    assert workflow_type_tags(run_tags=test_case.run_tags) == test_case.expected
