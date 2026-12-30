from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass
from uuid import uuid4

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import (
    GLOBAL_BRANCH_NAME,
    BranchSupportType,
    RelationshipCardinality,
    RelationshipKind,
    SchemaPathType,
)
from infrahub.core.migrations.schema.models import SchemaApplyMigrationData
from infrahub.core.migrations.schema.node_scope import (
    BranchDiffNodesScope,
    CreatedNodesScope,
    MigrationNodeScope,
    MigrationNodeScopeResolver,
    MigrationScopeSelector,
)
from infrahub.core.models import SchemaUpdateMigrationInfo
from infrahub.core.schema import AttributeSchema, MainSchemaTypes, NodeSchema, RelationshipSchema
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from tests.unit.core.migrations.schema.helpers import path_migration, schema_branch

NODE_IDS = ["17d6a2a0-0000-4000-8000-000000000001", "17d6a2a0-0000-4000-8000-000000000002"]

RACK = NodeSchema(
    name="Rack",
    namespace="Scope",
    branch=BranchSupportType.AWARE,
    attributes=[
        AttributeSchema(name="name", kind="Text", branch=BranchSupportType.AWARE),
        AttributeSchema(name="height", kind="Number", optional=True, branch=BranchSupportType.AWARE),
        AttributeSchema(name="asset_tag", kind="Text", optional=True, branch=BranchSupportType.AGNOSTIC),
        AttributeSchema(name="draft_note", kind="Text", optional=True, branch=BranchSupportType.LOCAL),
    ],
    relationships=[
        RelationshipSchema(
            name="site",
            kind=RelationshipKind.GENERIC,
            peer="ScopeSite",
            cardinality=RelationshipCardinality.ONE,
            optional=True,
            branch=BranchSupportType.AWARE,
        ),
        RelationshipSchema(
            name="draft_site",
            kind=RelationshipKind.GENERIC,
            peer="ScopeSite",
            identifier="scoperack__draft_site",
            cardinality=RelationshipCardinality.ONE,
            optional=True,
            branch=BranchSupportType.LOCAL,
        ),
    ],
)
SITE = NodeSchema(
    name="Site",
    namespace="Scope",
    branch=BranchSupportType.AGNOSTIC,
    attributes=[
        AttributeSchema(name="name", kind="Text", branch=BranchSupportType.AGNOSTIC),
        AttributeSchema(name="code", kind="Text", optional=True, branch=BranchSupportType.AGNOSTIC),
    ],
)
SCRATCH = NodeSchema(
    name="Scratch",
    namespace="Scope",
    branch=BranchSupportType.LOCAL,
    attributes=[
        AttributeSchema(name="name", kind="Text", branch=BranchSupportType.LOCAL),
        AttributeSchema(name="body", kind="Text", optional=True, branch=BranchSupportType.LOCAL),
    ],
)

BRANCH_ON_DEFAULT_BRANCH = CreatedNodesScope(
    branches=["main", GLOBAL_BRANCH_NAME],
    created_from=Timestamp("2026-03-04T05:06:07.000001Z"),
    created_to=Timestamp("2026-03-05T05:06:07.000000Z"),
)
DEFAULT_BRANCH_ON_BRANCH = BranchDiffNodesScope(diff_branch="branch-1")


def _without_attribute(schema: NodeSchema, name: str) -> NodeSchema:
    reduced = deepcopy(schema)
    reduced.attributes = [attribute for attribute in reduced.attributes if attribute.name != name]
    return reduced


def _without_relationship(schema: NodeSchema, name: str) -> NodeSchema:
    reduced = deepcopy(schema)
    reduced.relationships = [relationship for relationship in reduced.relationships if relationship.name != name]
    return reduced


def _renamed(schema: NodeSchema, schema_id: str, name: str) -> tuple[NodeSchema, NodeSchema]:
    """Return the schema with an ID, and a copy of it under another name, as a kind rename gives."""
    previous = deepcopy(schema)
    previous.id = schema_id
    renamed = deepcopy(previous)
    renamed.name = name
    return previous, renamed


def _data(
    node_scope: MigrationNodeScope | None,
    migration: SchemaUpdateMigrationInfo,
    previous: Sequence[MainSchemaTypes],
    new: Sequence[MainSchemaTypes],
) -> SchemaApplyMigrationData:
    return SchemaApplyMigrationData(
        branch=Branch(name="main", uuid=uuid4()),
        previous_schema=_schema(previous),
        new_schema=_schema(new),
        migrations=[migration],
        at=Timestamp("2026-03-05T05:06:07.000000Z"),
        node_scope=node_scope,
    )


def _schema(schemas: Sequence[MainSchemaTypes]) -> SchemaBranch:
    return schema_branch(*schemas)


@dataclass(frozen=True, kw_only=True)
class ScopeSelectionCase:
    name: str
    migration: SchemaUpdateMigrationInfo
    previous: Sequence[MainSchemaTypes]
    new: Sequence[MainSchemaTypes]
    runs_on_every_node: bool
    """Whether a step from a branch runs the migration on every node: it writes branch-local or branch-agnostic data, or removes a relationship."""


FULL = [RACK, SITE, SCRATCH]
OLD_SCRATCH, RENAMED_SCRATCH = _renamed(SCRATCH, schema_id="scratch-id", name="Notepad")
OLD_RACK, RENAMED_RACK = _renamed(RACK, schema_id="rack-id", name="Cabinet")

CASES: list[ScopeSelectionCase] = [
    ScopeSelectionCase(
        name="branch_aware_attribute_added",
        migration=path_migration(migration_name="node.attribute.add", schema_kind="ScopeRack", field_name="height"),
        previous=[_without_attribute(RACK, "height"), SITE, SCRATCH],
        new=FULL,
        runs_on_every_node=False,
    ),
    ScopeSelectionCase(
        name="branch_agnostic_attribute_added_to_a_branch_aware_kind",
        migration=path_migration(migration_name="node.attribute.add", schema_kind="ScopeRack", field_name="asset_tag"),
        previous=[_without_attribute(RACK, "asset_tag"), SITE, SCRATCH],
        new=FULL,
        runs_on_every_node=True,
    ),
    ScopeSelectionCase(
        name="attribute_added_to_a_branch_agnostic_kind",
        migration=path_migration(migration_name="node.attribute.add", schema_kind="ScopeSite", field_name="code"),
        previous=[RACK, _without_attribute(SITE, "code"), SCRATCH],
        new=FULL,
        runs_on_every_node=True,
    ),
    ScopeSelectionCase(
        name="attribute_added_to_a_branch_local_kind",
        migration=path_migration(migration_name="node.attribute.add", schema_kind="ScopeScratch", field_name="body"),
        previous=[RACK, SITE, _without_attribute(SCRATCH, "body")],
        new=FULL,
        runs_on_every_node=True,
    ),
    ScopeSelectionCase(
        name="branch_local_kind_renamed",
        migration=path_migration(
            migration_name="node.name.update",
            schema_kind="ScopeNotepad",
            path_type=SchemaPathType.NODE,
            property_name="name",
        ),
        previous=[RACK, SITE, OLD_SCRATCH],
        new=[RACK, SITE, RENAMED_SCRATCH],
        runs_on_every_node=True,
    ),
    ScopeSelectionCase(
        name="branch_local_attribute_added_to_a_branch_aware_kind",
        migration=path_migration(migration_name="node.attribute.add", schema_kind="ScopeRack", field_name="draft_note"),
        previous=[_without_attribute(RACK, "draft_note"), SITE, SCRATCH],
        new=FULL,
        runs_on_every_node=True,
    ),
    ScopeSelectionCase(
        name="branch_aware_attribute_removed",
        migration=path_migration(migration_name="node.attribute.remove", schema_kind="ScopeRack", field_name="height"),
        previous=FULL,
        new=[_without_attribute(RACK, "height"), SITE, SCRATCH],
        runs_on_every_node=False,
    ),
    ScopeSelectionCase(
        name="branch_local_attribute_removed",
        migration=path_migration(
            migration_name="node.attribute.remove", schema_kind="ScopeRack", field_name="draft_note"
        ),
        previous=FULL,
        new=[_without_attribute(RACK, "draft_note"), SITE, SCRATCH],
        runs_on_every_node=True,
    ),
    ScopeSelectionCase(
        name="branch_local_attribute_removed_from_a_renamed_kind",
        migration=path_migration(
            migration_name="node.attribute.remove", schema_kind="ScopeCabinet", field_name="draft_note"
        ),
        previous=[OLD_RACK, SITE, SCRATCH],
        new=[_without_attribute(RENAMED_RACK, "draft_note"), SITE, SCRATCH],
        runs_on_every_node=True,
    ),
    ScopeSelectionCase(
        name="branch_aware_relationship_removed",
        migration=path_migration(
            migration_name="node.relationship.remove",
            schema_kind="ScopeRack",
            path_type=SchemaPathType.RELATIONSHIP,
            field_name="site",
        ),
        previous=FULL,
        new=[_without_relationship(RACK, "site"), SITE, SCRATCH],
        runs_on_every_node=True,
    ),
    ScopeSelectionCase(
        name="branch_local_relationship_removed",
        migration=path_migration(
            migration_name="node.relationship.remove",
            schema_kind="ScopeRack",
            path_type=SchemaPathType.RELATIONSHIP,
            field_name="draft_site",
        ),
        previous=FULL,
        new=[_without_relationship(RACK, "draft_site"), SITE, SCRATCH],
        runs_on_every_node=True,
    ),
    ScopeSelectionCase(
        name="branch_local_kind_removed",
        migration=path_migration(
            migration_name="node.remove", schema_kind="ScopeScratch", path_type=SchemaPathType.NODE
        ),
        previous=FULL,
        new=[RACK, SITE],
        runs_on_every_node=True,
    ),
    ScopeSelectionCase(
        name="branch_aware_kind_removed",
        migration=path_migration(migration_name="node.remove", schema_kind="ScopeRack", path_type=SchemaPathType.NODE),
        previous=FULL,
        new=[SITE, SCRATCH],
        runs_on_every_node=False,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CASES])
def test_step_from_a_branch_runs_unmerged_data_migrations_and_relationship_removals_on_every_node(
    case: ScopeSelectionCase,
) -> None:
    data = _data(node_scope=BRANCH_ON_DEFAULT_BRANCH, migration=case.migration, previous=case.previous, new=case.new)

    selected = MigrationScopeSelector().scope_for(migration=case.migration, data=data, node_ids=NODE_IDS)

    assert selected == (None if case.runs_on_every_node else NODE_IDS)


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CASES])
def test_step_on_the_nodes_of_a_branch_diff_runs_every_migration_on_them(case: ScopeSelectionCase) -> None:
    data = _data(node_scope=DEFAULT_BRANCH_ON_BRANCH, migration=case.migration, previous=case.previous, new=case.new)

    selected = MigrationScopeSelector().scope_for(migration=case.migration, data=data, node_ids=NODE_IDS)

    assert selected == NODE_IDS


def test_step_from_a_branch_passes_an_empty_set_of_nodes_to_a_branch_aware_migration() -> None:
    case = CASES[0]
    data = _data(node_scope=BRANCH_ON_DEFAULT_BRANCH, migration=case.migration, previous=case.previous, new=case.new)

    selected = MigrationScopeSelector().scope_for(migration=case.migration, data=data, node_ids=[])

    assert selected == []


def test_migrations_with_no_scope_run_on_every_node() -> None:
    case = CASES[0]
    data = _data(node_scope=None, migration=case.migration, previous=case.previous, new=case.new)

    selected = MigrationScopeSelector().scope_for(migration=case.migration, data=data, node_ids=NODE_IDS)

    assert selected is None


def test_merge_scopes_include_global_creations_strictly_after_the_fork() -> None:
    scopes = MigrationNodeScopeResolver.merge_scopes(
        branch=Branch(name="branch-1", branched_from="2026-03-04T05:06:07.000000Z"),
        default_branch=Branch(name="main", is_default=True),
        at=BRANCH_ON_DEFAULT_BRANCH.created_to,
    )

    assert scopes == (DEFAULT_BRANCH_ON_BRANCH, BRANCH_ON_DEFAULT_BRANCH)
