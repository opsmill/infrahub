"""The nodes that each migration of a rebase changes, and what each node holds on the branch after the rebase."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.query.node import NodeListGetAttributeQuery
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.enums import SchemaChangeStepDirection
from infrahub.core.schema_change.factory import (
    build_rebase_application_repository,
    build_schema_change_history_reader,
)
from infrahub.database.validation import verify_graph
from tests.component.core.rebase.helpers import rebase_branch
from tests.helpers.branch_edges import read_edges
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, renamed_attribute, schema_file
from tests.helpers.stored_attributes import CALCULATED_ATTRIBUTES
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from _pytest.mark.structures import ParameterSet
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.relationship_schema import RelationshipSchema
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "schema-changes"
TAG_KIND = "TestingTag"
ASSET_KIND = "TestingAsset"
FIRST_TAG = "first"
SECOND_TAG = "second"
INITIAL_NOTE = "initial"
INITIAL_COLOR = "red"
CHANGED_VALUE = "changed"
DEFAULT_SIZE = 3
MIGRATIONS_PAGE_SIZE = 100

NAME: dict[str, Any] = {"name": "name", "kind": "Text"}
NOTE: dict[str, Any] = {"name": "note", "kind": "Text", "optional": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
SIZE: dict[str, Any] = {"name": "size", "kind": "Number", "optional": True, "default_value": DEFAULT_SIZE}

IDENTIFYING_ATTRIBUTES = frozenset({"name", "profile_name", "profile_priority"})
NODE_LABELS = frozenset({"Node", "CoreNode"})
PROFILE_LABELS = frozenset({"Node", "CoreNode", "CoreProfile", "LineageSource"})

DEFAULT_BRANCH_STEP = SchemaChangeStepDirection.DEFAULT_ON_BRANCH
BRANCH_STEP = SchemaChangeStepDirection.BRANCH_ON_DEFAULT

VALUES_MESSAGE = "the branch holds the values of the node in the new form of its kind"


class NodeOrigin(StrEnum):
    """Which side created a node or changed it, before the rebase."""

    CREATED_ON_THE_BRANCH = "created-on-the-branch"
    CHANGED_ON_THE_BRANCH = "changed-on-the-branch"
    CREATED_ON_THE_DEFAULT_BRANCH = "created-on-the-default-branch"
    CHANGED_ON_THE_DEFAULT_BRANCH = "changed-on-the-default-branch"
    UNCHANGED = "unchanged"


@dataclass(frozen=True)
class Side:
    """One of the two branches: the step that applies its schema change, and the nodes that it creates and changes."""

    step: SchemaChangeStepDirection
    created: NodeOrigin
    changed: NodeOrigin
    kind_prefix: str
    """The start of the name of each kind whose schema this side changes."""


DEFAULT_BRANCH_SIDE = Side(
    step=DEFAULT_BRANCH_STEP,
    created=NodeOrigin.CREATED_ON_THE_DEFAULT_BRANCH,
    changed=NodeOrigin.CHANGED_ON_THE_DEFAULT_BRANCH,
    kind_prefix="Main",
)
BRANCH_SIDE = Side(
    step=BRANCH_STEP,
    created=NodeOrigin.CREATED_ON_THE_BRANCH,
    changed=NodeOrigin.CHANGED_ON_THE_BRANCH,
    kind_prefix="Own",
)
SIDES = (DEFAULT_BRANCH_SIDE, BRANCH_SIDE)


def _tags(kind_name: str) -> dict[str, Any]:
    return {
        "name": "tags",
        "peer": TAG_KIND,
        "cardinality": "many",
        "optional": True,
        "identifier": f"{kind_name.lower()}__tag",
    }


def _kind_id(branch: Branch, kind_name: str) -> str:
    schema = registry.schema.get_schema_branch(name=branch.name)
    return schema.get(name=f"Testing{kind_name}", duplicate=False).get_id()


@dataclass(frozen=True, kw_only=True)
class SchemaChangeCase:
    """One schema change, which each side makes on a kind of its own, and the state that it gives a node."""

    name: str
    noun: str
    """The end of the name of the two kinds."""

    migration_name: str
    change: Callable[[Branch, str], dict[str, Any]]
    """Returns the definition to load on a branch for the kind with the name given."""

    values: dict[str, Any]
    """The values of a node that no side changed, without its name."""

    properties: dict[str, Any] = field(default_factory=lambda: {"generate_profile": False})
    has_tags: bool = True
    nbr_tags: int = 1
    """The number of tags of a node that no side changed."""

    changed_by_the_branch: str = "note"
    changed_by_the_default_branch: str = "note"
    is_on_profiles: bool = False
    new_noun: str | None = None
    new_namespace: str = "Testing"
    generics: frozenset[str] = frozenset()
    default_branch_step_writes_on: frozenset[NodeOrigin] = frozenset({NodeOrigin.CREATED_ON_THE_BRANCH})
    branch_step_writes_on: frozenset[NodeOrigin] = frozenset({NodeOrigin.CREATED_ON_THE_DEFAULT_BRANCH})

    def kind_name(self, side: Side) -> str:
        return f"{side.kind_prefix}{self.noun}"

    def node_kind(self, side: Side) -> str:
        """Return the kind of the nodes before the schema change."""
        return self._stored_kind(f"Testing{self.kind_name(side)}")

    def new_node_kind(self, side: Side) -> str:
        """Return the kind of the nodes after the schema change."""
        return self._stored_kind(self.new_kind(side))

    def new_kind(self, side: Side) -> str:
        """Return the kind that the schema change is made on, by the name that it has afterwards."""
        return f"{self.new_namespace}{side.kind_prefix}{self.new_noun or self.noun}"

    def changed_field(self, side: Side) -> str:
        """Return the attribute or the relationship that a side changes on a node."""
        return self.changed_by_the_default_branch if side is DEFAULT_BRANCH_SIDE else self.changed_by_the_branch

    def _stored_kind(self, kind: str) -> str:
        return f"Profile{kind}" if self.is_on_profiles else kind


REMOVED_KIND = SchemaChangeCase(
    name="kind-removed",
    noun="RemovedKind",
    migration_name="node.remove",
    change=lambda _, kind_name: kind_definition(kind_name, state="absent"),
    values={},
    nbr_tags=0,
)
UNIQUE_ATTRIBUTE = SchemaChangeCase(
    name="attribute-of-a-profile-made-unique",
    noun="UniqueAttribute",
    migration_name="attribute.unique.update",
    change=lambda _, kind_name: kind_definition(kind_name, attributes=[{**COLOR, "unique": True}]),
    values={"note": INITIAL_NOTE},
    properties={"generate_profile": True},
    nbr_tags=0,
    is_on_profiles=True,
)
AGNOSTIC_KIND = SchemaChangeCase(
    name="attribute-added-to-a-branch-agnostic-kind",
    noun="AgnosticKind",
    migration_name="node.attribute.add",
    change=lambda _, kind_name: kind_definition(kind_name, attributes=[SIZE], branch="agnostic"),
    values={"note": INITIAL_NOTE, "color": INITIAL_COLOR, "size": DEFAULT_SIZE},
    properties={"generate_profile": False, "branch": "agnostic"},
    has_tags=False,
    nbr_tags=0,
)
LOCAL_KIND = SchemaChangeCase(
    name="attribute-added-to-a-branch-local-kind",
    noun="LocalKind",
    migration_name="node.attribute.add",
    change=lambda _, kind_name: kind_definition(kind_name, attributes=[SIZE], branch="local"),
    values={"note": INITIAL_NOTE, "color": INITIAL_COLOR, "size": DEFAULT_SIZE},
    properties={"generate_profile": False, "branch": "local"},
    has_tags=False,
    nbr_tags=0,
)

SCHEMA_CHANGE_CASES = [
    SchemaChangeCase(
        name="attribute-added",
        noun="AddedAttribute",
        migration_name="node.attribute.add",
        change=lambda _, kind_name: kind_definition(kind_name, attributes=[SIZE]),
        values={"note": INITIAL_NOTE, "color": INITIAL_COLOR, "size": DEFAULT_SIZE},
    ),
    SchemaChangeCase(
        name="attribute-removed",
        noun="RemovedAttribute",
        migration_name="node.attribute.remove",
        change=lambda _, kind_name: kind_definition(kind_name, attributes=[{**COLOR, "state": "absent"}]),
        values={"note": INITIAL_NOTE},
    ),
    SchemaChangeCase(
        name="attribute-renamed",
        noun="RenamedAttribute",
        migration_name="attribute.name.update",
        change=lambda branch, kind_name: kind_definition(
            kind_name, attributes=[renamed_attribute(branch, f"Testing{kind_name}", COLOR, "paint")]
        ),
        values={"note": INITIAL_NOTE, "paint": INITIAL_COLOR},
    ),
    SchemaChangeCase(
        name="attribute-kind-changed",
        noun="RetypedAttribute",
        migration_name="attribute.kind.update",
        change=lambda _, kind_name: kind_definition(kind_name, attributes=[{**COLOR, "kind": "TextArea"}]),
        values={"note": INITIAL_NOTE, "color": INITIAL_COLOR},
        changed_by_the_branch="color",
        default_branch_step_writes_on=frozenset({NodeOrigin.CREATED_ON_THE_BRANCH, NodeOrigin.CHANGED_ON_THE_BRANCH}),
    ),
    SchemaChangeCase(
        name="relationship-removed",
        noun="RemovedRelationship",
        migration_name="node.relationship.remove",
        change=lambda _, kind_name: kind_definition(kind_name, relationships=[{**_tags(kind_name), "state": "absent"}]),
        values={"note": INITIAL_NOTE, "color": INITIAL_COLOR},
        nbr_tags=0,
        changed_by_the_branch="tags",
        changed_by_the_default_branch="tags",
        default_branch_step_writes_on=frozenset({NodeOrigin.CREATED_ON_THE_BRANCH, NodeOrigin.CHANGED_ON_THE_BRANCH}),
        branch_step_writes_on=frozenset(
            {NodeOrigin.CREATED_ON_THE_DEFAULT_BRANCH, NodeOrigin.CHANGED_ON_THE_DEFAULT_BRANCH}
        ),
    ),
    SchemaChangeCase(
        name="kind-renamed",
        noun="RenamedKind",
        migration_name="node.name.update",
        change=lambda branch, kind_name: {
            "id": _kind_id(branch, kind_name),
            "name": kind_name.replace("RenamedKind", "NewKind"),
            "namespace": "Testing",
        },
        values={"note": INITIAL_NOTE, "color": INITIAL_COLOR},
        new_noun="NewKind",
    ),
    SchemaChangeCase(
        name="namespace-changed",
        noun="MovedKind",
        migration_name="node.namespace.update",
        change=lambda branch, kind_name: {
            "id": _kind_id(branch, kind_name),
            "name": kind_name,
            "namespace": "Other",
        },
        values={"note": INITIAL_NOTE, "color": INITIAL_COLOR},
        new_namespace="Other",
    ),
    SchemaChangeCase(
        name="generic-inherited",
        noun="InheritingKind",
        migration_name="node.inherit_from.update",
        change=lambda _, kind_name: kind_definition(kind_name, inherit_from=[ASSET_KIND]),
        values={"note": INITIAL_NOTE, "color": INITIAL_COLOR},
        generics=frozenset({ASSET_KIND}),
    ),
    REMOVED_KIND,
    SchemaChangeCase(
        name="attribute-of-a-profile-made-read-only",
        noun="ReadOnlyAttribute",
        migration_name="attribute.read_only.update",
        change=lambda _, kind_name: kind_definition(kind_name, attributes=[{**COLOR, "read_only": True}]),
        values={"note": INITIAL_NOTE},
        properties={"generate_profile": True},
        nbr_tags=0,
        is_on_profiles=True,
    ),
    UNIQUE_ATTRIBUTE,
    SchemaChangeCase(
        name="attribute-of-a-profile-put-in-a-uniqueness-constraint",
        noun="UniqueTogether",
        migration_name="node.uniqueness_constraints.update",
        change=lambda _, kind_name: kind_definition(
            kind_name, uniqueness_constraints=[["name__value", "color__value"]]
        ),
        values={"note": INITIAL_NOTE},
        properties={"generate_profile": True},
        nbr_tags=0,
        is_on_profiles=True,
    ),
    AGNOSTIC_KIND,
    LOCAL_KIND,
]


@dataclass(frozen=True)
class NodeKey:
    """The place of one node in the matrix: its schema change, the side that made it, and the origin of the node."""

    case_name: str
    step: SchemaChangeStepDirection
    origin: NodeOrigin


@dataclass(frozen=True)
class NodeAfterRebase:
    labels: frozenset[str]
    values: dict[str, Any]
    """The values of the attributes, without those that identify the node and those that Infrahub calculates."""

    nbr_tags: int
    written_by: frozenset[SchemaChangeStepDirection]
    """The directions of the steps that opened or closed an edge of the node or of one of its fields."""


@dataclass(frozen=True)
class RebasedNodes:
    nodes: dict[NodeKey, NodeAfterRebase]
    migrations: dict[SchemaChangeStepDirection, set[tuple[str, str]]]
    """The kind and the name of each migration of the step of each direction."""


NOT_MIGRATED_BY_THE_STEP_OF_THE_DEFAULT_BRANCH = frozenset(
    NodeKey(case_name=case.name, step=DEFAULT_BRANCH_STEP, origin=NodeOrigin.CREATED_ON_THE_BRANCH)
    for case in (AGNOSTIC_KIND, LOCAL_KIND)
)

NODES_THAT_REFUSE_THE_REBASE = frozenset(
    NodeKey(case_name=REMOVED_KIND.name, step=removing_side.step, origin=changing_side.changed)
    for removing_side, changing_side in ((DEFAULT_BRANCH_SIDE, BRANCH_SIDE), (BRANCH_SIDE, DEFAULT_BRANCH_SIDE))
)
"""A node that one side changed, of a kind that the other side removed."""


def _node_cases() -> Iterable[ParameterSet]:
    for case in SCHEMA_CHANGE_CASES:
        for side in SIDES:
            for origin in NodeOrigin:
                key = NodeKey(case_name=case.name, step=side.step, origin=origin)
                if key in NODES_THAT_REFUSE_THE_REBASE:
                    continue
                marks = (
                    [
                        pytest.mark.xfail(
                            strict=True,
                            raises=pytest.RaisesExc(AssertionError, match=rf"^{VALUES_MESSAGE}\n"),
                            reason=(
                                "a step of the default branch migrates the nodes that the diff of the branch lists, and "
                                "the diff lists no node of a branch-agnostic or a branch-local kind"
                            ),
                        )
                    ]
                    if key in NOT_MIGRATED_BY_THE_STEP_OF_THE_DEFAULT_BRANCH
                    else []
                )
                yield pytest.param(case, side, origin, id=f"{case.name}-{side.step.value}-{origin.value}", marks=marks)


class NodeMatrix:
    """Creates and changes the nodes of every case on the two sides."""

    def __init__(self, *, db: InfrahubDatabase, tag_ids: list[str]) -> None:
        self.db = db
        self.tag_ids = tag_ids
        self.node_ids: dict[NodeKey, str] = {}

    async def create(self, *, branch: Branch, case: SchemaChangeCase, side: Side, origin: NodeOrigin) -> None:
        key = NodeKey(case_name=case.name, step=side.step, origin=origin)
        if key in NODES_THAT_REFUSE_THE_REBASE:
            return
        values: dict[str, Any] = {"name": origin.value}
        if case.is_on_profiles:
            # The name of a profile is unique among the profiles of every kind, and has at most 32 characters.
            values = {"profile_name": f"profile-{len(self.node_ids)}", "profile_priority": 1000}
        elif case.has_tags:
            values["tags"] = self.tag_ids[:1]
        node = await create_and_save(
            db=self.db, schema=case.node_kind(side), branch=branch, note=INITIAL_NOTE, color=INITIAL_COLOR, **values
        )
        self.node_ids[key] = node.id

    async def change(self, *, branch: Branch, case: SchemaChangeCase, side: Side, changing_side: Side) -> None:
        node_id = self.node_ids.get(NodeKey(case_name=case.name, step=side.step, origin=changing_side.changed))
        if node_id is None:
            return
        node = await NodeManager.get_one(db=self.db, branch=branch, id=node_id, raise_on_error=True)
        changed_field = case.changed_field(changing_side)
        if changed_field == "tags":
            await node.get_relationship("tags").update(db=self.db, data=self.tag_ids)
        else:
            node.get_attribute(changed_field).value = CHANGED_VALUE
        await node.save(db=self.db)


async def _read_writing_steps(
    db: InfrahubDatabase,
    branch: Branch,
    default_branch: Branch,
    direction_by_time: dict[str, SchemaChangeStepDirection],
) -> dict[str, set[SchemaChangeStepDirection]]:
    """Return the directions of the steps that wrote on each node, by the ID of the node."""
    edges = [
        edge
        for branch_name in (default_branch.name, GLOBAL_BRANCH_NAME, branch.name)
        for edge in (await read_edges(db=db, branch_name=branch_name)).values()
    ]
    nodes_of_field: defaultdict[str, set[str]] = defaultdict(set)
    for edge in edges:
        if edge.edge_type in {"HAS_ATTRIBUTE", "IS_RELATED"}:
            nodes_of_field[edge.end.properties["uuid"]].add(edge.start.properties["uuid"])
    writing_steps: defaultdict[str, set[SchemaChangeStepDirection]] = defaultdict(set)
    for edge in edges:
        start_id = edge.start.properties.get("uuid")
        if start_id is None:
            continue
        for time in {edge.properties.get("from"), edge.properties.get("to")} & direction_by_time.keys():
            for node_id in nodes_of_field.get(start_id, {start_id}):
                writing_steps[node_id].add(direction_by_time[time])
    return writing_steps


async def _count_tags(
    db: InfrahubDatabase, branch: Branch, kind: str, relationship: RelationshipSchema, node_ids: list[str]
) -> dict[str, int]:
    """Return the number of tags of each node, also when the schema of the branch no longer has the relationship."""
    peers = await NodeManager.query_peers(
        db=db, ids=node_ids, source_kind=kind, schema=relationship, filters={}, branch=branch
    )
    return {node_id: len([peer for peer in peers if peer.node_id == node_id]) for node_id in node_ids}


async def _read_rebased_nodes(
    db: InfrahubDatabase,
    branch: Branch,
    default_branch: Branch,
    base_schema: SchemaBranch,
    node_ids: dict[NodeKey, str],
) -> RebasedNodes:
    application = await build_rebase_application_repository(db=db).get_latest_merge_application(branch=branch.name)
    assert application is not None
    writing_steps = await _read_writing_steps(
        db=db,
        branch=branch,
        default_branch=default_branch,
        direction_by_time={step.at: step.direction for step in application.steps},
    )
    query = await NodeListGetAttributeQuery.init(db=db, branch=branch, ids=list(node_ids.values()))
    await query.execute(db=db)
    stored_nodes = query.get_attributes_group_by_node()
    nbr_tags = dict.fromkeys(node_ids.values(), 0)
    for case in SCHEMA_CHANGE_CASES:
        if case.has_tags and not case.is_on_profiles:
            for side in SIDES:
                nbr_tags |= await _count_tags(
                    db=db,
                    branch=branch,
                    kind=case.new_node_kind(side),
                    relationship=base_schema.get_node(name=case.node_kind(side)).get_relationship("tags"),
                    node_ids=[
                        node_id
                        for key, node_id in node_ids.items()
                        if (key.case_name, key.step) == (case.name, side.step)
                    ],
                )
    nodes: dict[NodeKey, NodeAfterRebase] = {}
    for key, node_id in node_ids.items():
        stored = stored_nodes.get(node_id)
        nodes[key] = NodeAfterRebase(
            labels=frozenset(stored.node.labels) if stored else frozenset(),
            values={
                name: attribute.value
                for name, attribute in (stored.attrs if stored else {}).items()
                if name not in CALCULATED_ATTRIBUTES | IDENTIFYING_ATTRIBUTES
            },
            nbr_tags=nbr_tags[node_id],
            written_by=frozenset(writing_steps.get(node_id, ())),
        )
    pages = await build_schema_change_history_reader(db=db).list_migrations(
        step_ids=[step.uuid for step in application.steps], limit=MIGRATIONS_PAGE_SIZE, offset=0
    )
    return RebasedNodes(
        nodes=nodes,
        migrations={
            step.direction: {
                (item.migration.schema_kind, item.migration.migration_name) for item in pages[step.uuid].migrations
            }
            for step in application.steps
        },
    )


class TestNodesThatEachMigrationOfARebaseChanges:
    """Each side makes every schema change on a kind of its own, and one rebase applies both.

    The default branch holds three nodes of each kind before the branch is created: each side changes one, and one stays
    unchanged. Each side also creates a node of each kind, always in the form that its own schema gives the kind.
    """

    @pytest.fixture(scope="class")
    async def rebased_nodes(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_schema_db_scope_class: None,
        dependency_provider_scope_class: Provider,
    ) -> RebasedNodes:
        default_branch = default_branch_scope_class
        kinds = [
            kind_definition(
                case.kind_name(side),
                attributes=[NAME, NOTE, COLOR],
                relationships=[_tags(case.kind_name(side))] if case.has_tags else [],
                **case.properties,
            )
            for case in SCHEMA_CHANGE_CASES
            for side in SIDES
        ]
        tag = kind_definition("Tag", attributes=[NAME], generate_profile=False)
        asset = kind_definition("Asset", attributes=[NAME], generate_profile=False)
        await load_schema_on_branch(
            db=db, branch=default_branch, schema=SchemaRoot(**schema_file(*kinds, tag, generics=[asset]))
        )
        tags = [
            await create_and_save(db=db, schema=TAG_KIND, branch=default_branch, name=name)
            for name in (FIRST_TAG, SECOND_TAG)
        ]
        matrix = NodeMatrix(db=db, tag_ids=[tag.id for tag in tags])
        for case in SCHEMA_CHANGE_CASES:
            for side in SIDES:
                for origin in (DEFAULT_BRANCH_SIDE.changed, BRANCH_SIDE.changed, NodeOrigin.UNCHANGED):
                    await matrix.create(branch=default_branch, case=case, side=side, origin=origin)
        branch = await create_branch(db=db, branch_name=BRANCH_NAME)
        base_schema = registry.schema.get_schema_branch(name=default_branch.name).duplicate()

        for side, side_branch in ((DEFAULT_BRANCH_SIDE, default_branch), (BRANCH_SIDE, branch)):
            for case in SCHEMA_CHANGE_CASES:
                await matrix.create(branch=side_branch, case=case, side=side, origin=side.created)
                for kind_side in SIDES:
                    await matrix.change(branch=side_branch, case=case, side=kind_side, changing_side=side)
            changes = [case.change(side_branch, case.kind_name(side)) for case in SCHEMA_CHANGE_CASES]
            await load_schema_on_branch(db=db, branch=side_branch, schema=SchemaRoot(**schema_file(*changes)))
        for side, other_side, side_branch in (
            (DEFAULT_BRANCH_SIDE, BRANCH_SIDE, default_branch),
            (BRANCH_SIDE, DEFAULT_BRANCH_SIDE, branch),
        ):
            for case in SCHEMA_CHANGE_CASES:
                await matrix.create(branch=side_branch, case=case, side=other_side, origin=side.created)

        rebased = await rebase_branch(
            db=db, default_branch=default_branch, branch=branch, dependency_provider=dependency_provider_scope_class
        )

        return await _read_rebased_nodes(
            db=db, branch=rebased, default_branch=default_branch, base_schema=base_schema, node_ids=matrix.node_ids
        )

    @pytest.mark.parametrize("side", [pytest.param(side, id=side.step.value) for side in SIDES])
    async def test_step_of_each_side_runs_the_migration_of_each_schema_change(
        self, rebased_nodes: RebasedNodes, side: Side
    ) -> None:
        assert rebased_nodes.migrations[side.step] == {
            *((case.new_kind(side), case.migration_name) for case in SCHEMA_CHANGE_CASES),
            (UNIQUE_ATTRIBUTE.new_kind(side), "node.uniqueness_constraints.update"),
        }

    @pytest.mark.parametrize(("case", "side", "origin"), _node_cases())
    async def test_node_is_in_the_new_form_and_only_the_expected_step_wrote_on_it(
        self, rebased_nodes: RebasedNodes, case: SchemaChangeCase, side: Side, origin: NodeOrigin
    ) -> None:
        values = dict(case.values)
        nbr_tags = case.nbr_tags
        for changing_side in SIDES:
            changed_field = case.changed_field(changing_side)
            if origin is changing_side.changed and changed_field in values:
                values[changed_field] = CHANGED_VALUE
        base_labels = PROFILE_LABELS if case.is_on_profiles else NODE_LABELS
        labels = {case.new_node_kind(side)} | case.generics | base_labels if values else set()
        writes_on = case.default_branch_step_writes_on if side is DEFAULT_BRANCH_SIDE else case.branch_step_writes_on
        written_by = {side.step} if origin in writes_on else set()

        node = rebased_nodes.nodes[NodeKey(case_name=case.name, step=side.step, origin=origin)]

        assert node.labels == labels
        assert node.nbr_tags == nbr_tags
        assert node.values == values, VALUES_MESSAGE
        assert node.written_by == written_by

    async def test_graph_is_valid(self, db: InfrahubDatabase, rebased_nodes: RebasedNodes) -> None:
        await verify_graph(db=db)
