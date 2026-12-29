from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest

from infrahub.core.regeneration.definition_selection import DefinitionChangeSelector
from infrahub.core.regeneration.models import (
    DefinitionSelect,
    DefinitionSelection,
    RegenerationReason,
    RegenerationTrigger,
)
from infrahub.core.regeneration.profiles import SchemaProfileExpander
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.message_bus.types import (
    ProposedChangeArtifactDefinition,
    ProposedChangeBranchDiff,
    ProposedChangeRepository,
)
from tests.helpers.diff_summary import node_diff
from tests.helpers.merge_recompute.dataset import PROFILE_NODE_KIND, build_profile_schema

if TYPE_CHECKING:
    from infrahub_sdk.diff import NodeDiff

BRANCH = "test-definition-selection"
OTHER_BRANCH = "main"
QUERY_ID = "11111111-1111-1111-1111-111111111111"
DEFINITION_ID = "22222222-2222-2222-2222-222222222222"
OTHER_ID = "33333333-3333-3333-3333-333333333333"
REPOSITORY_ID = "44444444-4444-4444-4444-444444444444"
OTHER_REPOSITORY_ID = "55555555-5555-5555-5555-555555555555"
TEMPLATE_PATH = "templates/device.j2"
PROFILE_KIND = f"Profile{PROFILE_NODE_KIND}"

QUERY_CHANGED_TRIGGER = RegenerationTrigger(
    code=RegenerationReason.QUERY_CHANGED,
    detail=(
        f"Definition device-config ({DEFINITION_ID}): GraphQL query device_query ({QUERY_ID}) was modified - "
        "all artifacts of this definition will regenerate."
    ),
)
DEFINITION_CHANGED_TRIGGER = RegenerationTrigger(
    code=RegenerationReason.DEFINITION_CHANGED,
    detail=(
        f"Definition device-config ({DEFINITION_ID}): definition node was modified (name) - "
        "all artifacts of this definition will regenerate."
    ),
)
FILE_IN_CLOSURE_TRIGGER = RegenerationTrigger(
    code=RegenerationReason.FILE_IN_CLOSURE,
    detail=(
        f"Definition device-config: file {TEMPLATE_PATH} changed and is in this transform's dependency closure - "
        "all artifacts will regenerate."
    ),
)
DEPENDENCIES_NULL_TRIGGER = RegenerationTrigger(
    code=RegenerationReason.DEPENDENCIES_NULL,
    detail=(
        "Definition device-config: transform was imported before this feature deployed (dependencies=null) - "
        "falling back to regenerate-on-any-file-change. The next re-import of this transform will populate "
        "its dependency closure."
    ),
)


@pytest.fixture
def schema_expander() -> SchemaProfileExpander:
    manager = SchemaManager()
    schema_branch = SchemaBranch(cache={}, name=BRANCH)
    schema_branch.load_schema(schema=build_profile_schema())
    schema_branch.process()
    manager.set_schema_branch(name=BRANCH, schema=schema_branch)
    return SchemaProfileExpander(schema_manager=manager)


def _definition(*, dependencies: list[str] | None) -> ProposedChangeArtifactDefinition:
    return ProposedChangeArtifactDefinition(
        definition_id=DEFINITION_ID,
        definition_name="device-config",
        artifact_name="config",
        query_name="device_query",
        query_id=QUERY_ID,
        query_payload="query { TestingProfileNode { edges { node { id } } } }",
        repository_id=REPOSITORY_ID,
        transform_kind="CoreTransformJinja2",
        template_path=TEMPLATE_PATH,
        content_type="text/plain",
        timeout=10,
        dependencies=dependencies,
        dependencies_complete=True if dependencies is not None else None,
    )


def _repository(*, repository_id: str, files_changed: list[str]) -> ProposedChangeRepository:
    return ProposedChangeRepository(
        repository_id=repository_id,
        repository_name="config-repo",
        read_only=False,
        source_branch=BRANCH,
        destination_branch=OTHER_BRANCH,
        internal_status="active",
        files_changed=files_changed,
    )


@dataclass(frozen=True, kw_only=True)
class DefinitionSelectionCase:
    name: str
    diff_summary: list[NodeDiff] = field(default_factory=list)
    repositories: list[ProposedChangeRepository] = field(default_factory=list)
    dependencies: list[str] | None = field(default_factory=lambda: [TEMPLATE_PATH])
    query_kinds: set[str] = field(default_factory=lambda: {PROFILE_NODE_KIND})
    expected: DefinitionSelection


DEFINITION_SELECTION_CASES = [
    DefinitionSelectionCase(
        name="query_changed",
        diff_summary=[node_diff(node_id=QUERY_ID, kind="CoreGraphQLQuery", branch=BRANCH, field_names=["query"])],
        expected=DefinitionSelection(flags=DefinitionSelect.QUERY_CHANGED, reasons=[QUERY_CHANGED_TRIGGER]),
    ),
    DefinitionSelectionCase(
        name="definition_changed",
        diff_summary=[
            node_diff(node_id=DEFINITION_ID, kind="CoreArtifactDefinition", branch=BRANCH, field_names=["name"])
        ],
        expected=DefinitionSelection(flags=DefinitionSelect.DEFINITION_CHANGED, reasons=[DEFINITION_CHANGED_TRIGGER]),
    ),
    DefinitionSelectionCase(
        name="transform_changed",
        repositories=[_repository(repository_id=REPOSITORY_ID, files_changed=[TEMPLATE_PATH])],
        expected=DefinitionSelection(flags=DefinitionSelect.FILE_CHANGES, reasons=[FILE_IN_CLOSURE_TRIGGER]),
    ),
    DefinitionSelectionCase(
        name="transform_without_a_closure_changed_with_any_file",
        repositories=[_repository(repository_id=REPOSITORY_ID, files_changed=["README.md"])],
        dependencies=None,
        expected=DefinitionSelection(flags=DefinitionSelect.FILE_CHANGES, reasons=[DEPENDENCIES_NULL_TRIGGER]),
    ),
    DefinitionSelectionCase(
        name="file_change_in_another_repository_is_ignored",
        repositories=[_repository(repository_id=OTHER_REPOSITORY_ID, files_changed=[TEMPLATE_PATH])],
        expected=DefinitionSelection(flags=DefinitionSelect.NONE, reasons=[]),
    ),
    DefinitionSelectionCase(
        name="modified_kind_read_by_the_query",
        diff_summary=[node_diff(node_id=OTHER_ID, kind=PROFILE_NODE_KIND, branch=BRANCH, field_names=["name"])],
        expected=DefinitionSelection(flags=DefinitionSelect.MODIFIED_KINDS, reasons=[]),
    ),
    DefinitionSelectionCase(
        name="profile_change_selects_a_query_reading_the_profiled_kind",
        diff_summary=[node_diff(node_id=OTHER_ID, kind=PROFILE_KIND, branch=BRANCH, field_names=["description"])],
        expected=DefinitionSelection(flags=DefinitionSelect.MODIFIED_KINDS, reasons=[]),
    ),
    DefinitionSelectionCase(
        name="modified_kind_on_another_branch_is_ignored",
        diff_summary=[node_diff(node_id=OTHER_ID, kind=PROFILE_NODE_KIND, branch=OTHER_BRANCH, field_names=["name"])],
        expected=DefinitionSelection(flags=DefinitionSelect.NONE, reasons=[]),
    ),
    DefinitionSelectionCase(
        name="every_change_together",
        diff_summary=[
            node_diff(node_id=QUERY_ID, kind="CoreGraphQLQuery", branch=BRANCH, field_names=["query"]),
            node_diff(node_id=DEFINITION_ID, kind="CoreArtifactDefinition", branch=BRANCH, field_names=["name"]),
        ],
        repositories=[_repository(repository_id=REPOSITORY_ID, files_changed=[TEMPLATE_PATH])],
        query_kinds={"CoreGraphQLQuery"},
        expected=DefinitionSelection(
            flags=DefinitionSelect.QUERY_CHANGED
            | DefinitionSelect.DEFINITION_CHANGED
            | DefinitionSelect.FILE_CHANGES
            | DefinitionSelect.MODIFIED_KINDS,
            reasons=[QUERY_CHANGED_TRIGGER, DEFINITION_CHANGED_TRIGGER, FILE_IN_CLOSURE_TRIGGER],
        ),
    ),
    DefinitionSelectionCase(
        name="nothing_changed",
        diff_summary=[node_diff(node_id=OTHER_ID, kind="TestingProfilePeer", branch=BRANCH, field_names=["name"])],
        repositories=[_repository(repository_id=REPOSITORY_ID, files_changed=["README.md"])],
        expected=DefinitionSelection(flags=DefinitionSelect.NONE, reasons=[]),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(c, id=c.name) for c in DEFINITION_SELECTION_CASES])
def test_definition_change_selector(case: DefinitionSelectionCase, schema_expander: SchemaProfileExpander) -> None:
    selector = DefinitionChangeSelector(
        diff_summary=case.diff_summary,
        branch_diff=ProposedChangeBranchDiff(repositories=case.repositories, pipeline_id=uuid.uuid4()),
        schema_expander=schema_expander,
        branch=BRANCH,
    )

    selection = selector.select(definition=_definition(dependencies=case.dependencies), query_kinds=case.query_kinds)

    assert selection == case.expected
    assert selection.selected is bool(case.expected.flags)
