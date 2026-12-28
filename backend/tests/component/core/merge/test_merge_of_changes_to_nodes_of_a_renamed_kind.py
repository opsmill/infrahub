"""The nodes of a kind that one side of a merge changed, and the merge of a branch when one side renamed that kind."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import RelationshipStatus
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.ownership.models import NODE_HOLDER
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.core.schema_change.kind_node_change_repository import (
    KindNodeChangeRepository,
    KindNodeChanges,
    KindNodeChangesQuery,
)
from infrahub.core.schema_change.replay.renamed_kind_node_detector import ADDED_ATTRIBUTE_CHANGES, EVERY_NODE_CHANGE
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.exceptions import MergeSchemaChangesRefusedError
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.db_validation import active_value_labels
from tests.helpers.ownership import set_owners
from tests.helpers.planner_statistics import refresh_planner_statistics
from tests.helpers.query_plan import explain_plan_operators
from tests.helpers.schema_load import kind_definition, schema_file, store_default_branch_schema
from tests.node_creation import create_and_save

from .helpers import merge_with_the_components_of_a_merge

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.renamed_kind_node_detector import NodeEdgeStatuses
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "rename-tag"
USER_ID = "merge-user"
TAG = "TestingTag"
LABEL = "TestingLabel"
OWNER = "TestingOwner"
BADGE = "TestingBadge"
STICKER = "TestingSticker"
STAMP = "TestingStamp"
READ_FIELDS = ("name", "color", "owners")
MAX_LISTED = 10

NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
OWNERS: dict[str, Any] = {
    "name": "owners",
    "peer": OWNER,
    "cardinality": "many",
    "optional": True,
    "identifier": "tag__owner",
}
SIZE: dict[str, Any] = {"name": "size", "kind": "Text", "optional": True}
WHOLE_GRAPH_SCANS = (
    "AllNodesScan",
    "AllRelationshipsScan",
    "RelationshipTypeScan",
    "NodeByLabelScan",
    "UnionNodeByLabelsScan",
    "NodeIndexScan",
    "RelationshipIndexScan",
)


@dataclass(frozen=True)
class TagData:
    """The tag, created before the branch with `owner-one` as its owner, and an owner that no tag has yet."""

    tag_id: str
    owner_one_id: str
    owner_two_id: str


def _tag_file(attributes: list[dict[str, Any]], relationships: list[dict[str, Any]]) -> dict[str, Any]:
    return schema_file(
        kind_definition("Owner", attributes=[NAME]),
        kind_definition("Tag", attributes=attributes, relationships=relationships),
    )


async def _rename_tag_to_label(db: InfrahubDatabase, branch: Branch) -> None:
    """Load the tag kind on `branch` under the name `TestingLabel`, by its ID, with its fields as they are."""
    tag = registry.schema.get_schema_branch(name=branch.name).get(name=TAG, duplicate=False)
    label = kind_definition(
        "Label",
        id=tag.get_id(),
        attributes=[
            {"id": a.get_id(), "name": a.name, "kind": a.kind, "optional": a.optional, "unique": a.unique}
            for a in tag.attributes
            if not a.inherited
        ],
        relationships=[
            {
                "id": r.get_id(),
                "name": r.name,
                "peer": r.peer,
                "cardinality": r.cardinality.value,
                "optional": r.optional,
                "identifier": r.identifier,
            }
            for r in tag.relationships
            if r.name in READ_FIELDS
        ],
    )
    await load_schema_file(db=db, branch=branch, schema_file=schema_file(label))


async def _read_tag(db: InfrahubDatabase, branch: Branch, tag_id: str) -> dict[str, Any] | None:
    """Return the kind of the tag, the value of each of its attributes and the IDs of its peers, on `branch`."""
    node = await NodeManager.get_one(db=db, branch=branch, id=tag_id)
    if node is None:
        return None
    schema = node.get_schema()
    read: dict[str, Any] = {"kind": node.get_kind()}
    for name in schema.attribute_names:
        if name in READ_FIELDS:
            read[name] = getattr(node, name).value
    for name in schema.relationship_names:
        if name in READ_FIELDS:
            read[name] = sorted(await node.get_relationship(name).get_peers(db=db))
    return read


async def _add_owner_two(db: InfrahubDatabase, branch: Branch, data: TagData) -> None:
    tag = await NodeManager.get_one(db=db, branch=branch, id=data.tag_id, raise_on_error=True)
    await tag.owners.update(db=db, data=[data.owner_one_id, data.owner_two_id])
    await tag.save(db=db)


async def _remove_color(db: InfrahubDatabase, branch: Branch, data: TagData) -> None:
    await load_schema_file(db=db, branch=branch, schema_file=_tag_file([NAME, {**COLOR, "state": "absent"}], [OWNERS]))


async def _rename_the_value(db: InfrahubDatabase, branch: Branch, data: TagData) -> None:
    tag = await NodeManager.get_one(db=db, branch=branch, id=data.tag_id, raise_on_error=True)
    tag.name.value = "tag-renamed"
    await tag.save(db=db)


type Change = Callable[[InfrahubDatabase, Branch, TagData], Awaitable[None]]

REFUSAL_TEXT = (
    "The branch renamed the kind 'TestingTag' to 'TestingLabel', and the default branch deleted, added an attribute "
    "to or changed the peers of 1 node of that kind ({tag_id}). Make the branch's changes "
    "again on a new branch without the rename."
)


@dataclass(frozen=True)
class MergedCase:
    name: str
    default_branch_renames: bool
    """Whether the default branch renames the kind and the branch changes the tag, or the reverse."""

    change: Change
    expected_tag: Callable[[TagData], dict[str, Any]]


MERGED_CASES: list[MergedCase] = [
    MergedCase(
        name="default_branch_changes_the_value_of_an_attribute_from_before_the_branch",
        default_branch_renames=False,
        change=_rename_the_value,
        expected_tag=lambda data: {"kind": LABEL, "name": "tag-renamed", "owners": [data.owner_one_id]},
    ),
    MergedCase(
        name="branch_adds_a_peer_through_a_relationship_from_before_the_branch",
        default_branch_renames=True,
        change=_add_owner_two,
        expected_tag=lambda data: {
            "kind": LABEL,
            "name": "tag-one",
            "owners": sorted([data.owner_one_id, data.owner_two_id]),
        },
    ),
]


async def _prepare(
    db: InfrahubDatabase,
    default_branch: Branch,
    *,
    default_branch_renames: bool,
    change: Change,
    tag_color: str | None = None,
) -> tuple[Branch, TagData]:
    """Create the tag and the branch, then rename the kind on one side and make the change on the other side.

    Args:
        tag_color: When given, the tag kind has the attribute `color` and the tag has this value before the branch.

    """
    await store_default_branch_schema(db=db, default_branch=default_branch)
    attributes = [NAME] if tag_color is None else [NAME, COLOR]
    await load_schema_file(db=db, branch=default_branch, schema_file=_tag_file(attributes, [OWNERS]))
    owner_one = await create_and_save(db=db, branch=default_branch, schema=OWNER, name="owner-one")
    owner_two = await create_and_save(db=db, branch=default_branch, schema=OWNER, name="owner-two")
    color = {} if tag_color is None else {"color": tag_color}
    tag = await create_and_save(db=db, branch=default_branch, schema=TAG, name="tag-one", owners=[owner_one], **color)
    data = TagData(tag_id=tag.id, owner_one_id=owner_one.id, owner_two_id=owner_two.id)
    branch = await create_branch(branch_name=BRANCH_NAME, db=db)
    renaming, changing = (default_branch, branch) if default_branch_renames else (branch, default_branch)
    await _rename_tag_to_label(db=db, branch=renaming)
    await change(db, changing, data)
    return branch, data


@dataclass(frozen=True)
class KindNodeChangeDataset:
    """The nodes of the default branch from before the branch, and what each side changed afterwards.

    The default branch changed the name of `tag-value`, added a peer to `tag-peer-added`, deleted `tag-deleted`, added
    a peer to `tag-peer-removed` and then removed it, added the attribute `color` to the badges, removed the attribute
    `color` from the stickers and created `tag-after`. The branch added a peer to `tag-branch-peer`, removed the peer of
    `tag-branch-peer-removed`, added a peer to `tag-branch-peer-added-then-removed` and then removed it, deleted
    `tag-branch-deleted` and `tag-branch-deleted-without-peer`, added a peer to `tag-branch-peer-then-deleted` and then
    deleted it, set an owner on `tag-branch-owner`, changed the owner of `tag-branch-owner-set-back` and set it back, made
    `tag-branch-source-of-an-owner` a source of `owner-two`, changed the name of `tag-branch-value`, added the attribute
    `size` to the stickers, added the attribute `size` to the badges and then removed it, removed the attribute `color` from
    the stamps, and created `sticker-on-branch` with a size.
    """

    branch: Branch
    branched_from: Timestamp
    node_ids: dict[str, str]
    """The ID of each node, by its name."""

    def sorted_ids(self, *names: str) -> tuple[str, ...]:
        return tuple(sorted(self.node_ids[name] for name in names))


async def _update_tag(db: InfrahubDatabase, branch: Branch, tag_id: str, **values: Any) -> None:
    tag = await NodeManager.get_one(db=db, branch=branch, id=tag_id, raise_on_error=True)
    if "name" in values:
        tag.name.value = values["name"]
    if "owners" in values:
        await tag.owners.update(db=db, data=values["owners"])
    await tag.save(db=db)


@dataclass(frozen=True)
class EdgeReadCase:
    name: str
    changed_on_default_branch: bool
    edge_statuses: NodeEdgeStatuses


EDGE_READ_CASES: list[EdgeReadCase] = [
    EdgeReadCase(
        name="default_branch_from_its_edges_after_the_branch",
        changed_on_default_branch=True,
        edge_statuses={
            DatabaseEdgeType.IS_PART_OF: (RelationshipStatus.ACTIVE, RelationshipStatus.DELETED),
            DatabaseEdgeType.HAS_ATTRIBUTE: (RelationshipStatus.ACTIVE,),
            DatabaseEdgeType.IS_RELATED: (RelationshipStatus.ACTIVE, RelationshipStatus.DELETED),
        },
    ),
    EdgeReadCase(
        name="branch_from_its_attribute_edges",
        changed_on_default_branch=False,
        edge_statuses={DatabaseEdgeType.HAS_ATTRIBUTE: (RelationshipStatus.ACTIVE,)},
    ),
    EdgeReadCase(
        name="branch_from_the_edges_of_every_change",
        changed_on_default_branch=False,
        edge_statuses=EVERY_NODE_CHANGE.edge_statuses,
    ),
]
NODE_KIND_INDEX_SEEK = re.compile(r"^NodeIndexSeek\S*: RANGE INDEX n:Node\(kind\) WHERE kind ")


class TestKindNodeChangeRepository:
    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> KindNodeChangeDataset:
        default_branch = default_branch_scope_class
        await store_default_branch_schema(db=db, default_branch=default_branch)
        await load_schema_file(
            db=db,
            branch=default_branch,
            schema_file=schema_file(
                kind_definition("Owner", attributes=[NAME]),
                kind_definition("Tag", attributes=[NAME], relationships=[OWNERS]),
                kind_definition("Badge", attributes=[NAME]),
                kind_definition("Sticker", attributes=[NAME, COLOR]),
                kind_definition("Stamp", attributes=[NAME, COLOR]),
            ),
        )
        owner_one = await create_and_save(db=db, branch=default_branch, schema=OWNER, name="owner-one")
        owner_two = await create_and_save(db=db, branch=default_branch, schema=OWNER, name="owner-two")
        node_ids = {"owner-one": owner_one.id, "owner-two": owner_two.id}
        for name in (
            "tag-unchanged",
            "tag-value",
            "tag-peer-added",
            "tag-deleted",
            "tag-peer-removed",
            "tag-branch-peer",
            "tag-branch-peer-removed",
            "tag-branch-peer-added-then-removed",
            "tag-branch-deleted",
            "tag-branch-peer-then-deleted",
            "tag-branch-owner",
            "tag-branch-source-of-an-owner",
            "tag-branch-value",
            "tag-branch-owner-set-back",
        ):
            tag = await create_and_save(db=db, branch=default_branch, schema=TAG, name=name, owners=[owner_one])
            node_ids[name] = tag.id
        await set_owners(
            db=db, branch=default_branch, node_id=node_ids["tag-branch-owner-set-back"], owner_ids=(owner_one.id,)
        )
        tag = await create_and_save(db=db, branch=default_branch, schema=TAG, name="tag-branch-deleted-without-peer")
        node_ids["tag-branch-deleted-without-peer"] = tag.id
        for name in ("badge-one", "badge-two"):
            node_ids[name] = (await create_and_save(db=db, branch=default_branch, schema=BADGE, name=name)).id
        sticker = await create_and_save(db=db, branch=default_branch, schema=STICKER, name="sticker-one", color="blue")
        node_ids["sticker-one"] = sticker.id
        stamp = await create_and_save(db=db, branch=default_branch, schema=STAMP, name="stamp-one", color="red")
        node_ids["stamp-one"] = stamp.id
        branch = await create_branch(branch_name=BRANCH_NAME, db=db)

        await _update_tag(db, default_branch, node_ids["tag-value"], name="tag-value-renamed")
        await _update_tag(db, default_branch, node_ids["tag-peer-added"], owners=[owner_one.id, owner_two.id])
        deleted = await NodeManager.get_one(
            db=db, branch=default_branch, id=node_ids["tag-deleted"], raise_on_error=True
        )
        await deleted.delete(db=db)
        await _update_tag(db, default_branch, node_ids["tag-peer-removed"], owners=[owner_one.id, owner_two.id])
        await _update_tag(db, default_branch, node_ids["tag-peer-removed"], owners=[owner_one.id])
        await load_schema_file(
            db=db,
            branch=default_branch,
            schema_file=schema_file(
                kind_definition("Badge", attributes=[NAME, COLOR]),
                kind_definition("Sticker", attributes=[NAME, {**COLOR, "state": "absent"}]),
            ),
        )
        node_ids["tag-after"] = (await create_and_save(db=db, branch=default_branch, schema=TAG, name="tag-after")).id

        both_owners = [owner_one.id, owner_two.id]
        await _update_tag(db, branch, node_ids["tag-branch-peer"], owners=both_owners)
        await _update_tag(db, branch, node_ids["tag-branch-peer-removed"], owners=[])
        await _update_tag(db, branch, node_ids["tag-branch-peer-added-then-removed"], owners=both_owners)
        await _update_tag(db, branch, node_ids["tag-branch-peer-added-then-removed"], owners=[owner_one.id])
        await _update_tag(db, branch, node_ids["tag-branch-peer-then-deleted"], owners=both_owners)
        for name in ("tag-branch-deleted", "tag-branch-deleted-without-peer", "tag-branch-peer-then-deleted"):
            deleted = await NodeManager.get_one(db=db, branch=branch, id=node_ids[name], raise_on_error=True)
            await deleted.delete(db=db)
        await _update_tag(db, branch, node_ids["tag-branch-value"], name="tag-branch-value-renamed")
        await set_owners(db=db, branch=branch, node_id=node_ids["tag-branch-owner"], owner_ids=(owner_two.id,))
        for owner in (owner_two, owner_one):
            await set_owners(db=db, branch=branch, node_id=node_ids["tag-branch-owner-set-back"], owner_ids=(owner.id,))
        await set_owners(
            db=db,
            branch=branch,
            node_id=owner_two.id,
            owner_ids=(node_ids["tag-branch-source-of-an-owner"],),
            holder=NODE_HOLDER.sources(),
        )
        await load_schema_file(
            db=db,
            branch=branch,
            schema_file=schema_file(
                kind_definition("Sticker", attributes=[NAME, COLOR, SIZE]),
                kind_definition("Stamp", attributes=[NAME, {**COLOR, "state": "absent"}]),
            ),
        )
        await load_schema_file(
            db=db, branch=branch, schema_file=schema_file(kind_definition("Badge", attributes=[NAME, SIZE]))
        )
        await load_schema_file(
            db=db,
            branch=branch,
            schema_file=schema_file(kind_definition("Badge", attributes=[NAME, {**SIZE, "state": "absent"}])),
        )
        created_on_branch = await create_and_save(
            db=db, branch=branch, schema=STICKER, name="sticker-two", size="large"
        )
        node_ids["sticker-on-branch"] = created_on_branch.id
        return KindNodeChangeDataset(
            branch=branch, branched_from=Timestamp(branch.get_branched_from()), node_ids=node_ids
        )

    @pytest.fixture(scope="class")
    def repository(self, db: InfrahubDatabase, default_branch_scope_class: Branch) -> KindNodeChangeRepository:
        return KindNodeChangeRepository(db=db, default_branch=default_branch_scope_class.name)

    async def test_nodes_that_the_default_branch_deleted_or_gave_an_attribute_or_a_peer_are_read_by_kind(
        self, repository: KindNodeChangeRepository, dataset: KindNodeChangeDataset
    ) -> None:
        """The nodes that a merge would not change wrongly are left out.

        These are a new value, a removed attribute, a peer added and then removed, a node created after the branch and a
        kind not asked for.
        """
        changes = await repository.get_nodes_changed_on_default_branch(
            kinds=[TAG, BADGE, STICKER], branched_from=dataset.branched_from, max_listed=MAX_LISTED
        )

        assert changes == [
            KindNodeChanges(kind=BADGE, node_ids=dataset.sorted_ids("badge-one", "badge-two"), total=2),
            KindNodeChanges(kind=TAG, node_ids=dataset.sorted_ids("tag-peer-added", "tag-deleted"), total=2),
        ]

    async def test_nodes_past_the_listed_number_are_counted_but_not_listed(
        self, repository: KindNodeChangeRepository, dataset: KindNodeChangeDataset
    ) -> None:
        changes = await repository.get_nodes_changed_on_default_branch(
            kinds=[TAG], branched_from=dataset.branched_from, max_listed=1
        )

        first_id = dataset.sorted_ids("tag-peer-added", "tag-deleted")[0]
        assert changes == [KindNodeChanges(kind=TAG, node_ids=(first_id,), total=2)]

    async def test_nodes_to_which_the_branch_added_an_attribute_are_read_without_the_nodes_that_it_created(
        self, repository: KindNodeChangeRepository, dataset: KindNodeChangeDataset
    ) -> None:
        """A peer that the branch added does not count, nor an attribute that it added and then removed."""
        changes = await repository.get_nodes_changed_on_branch(
            kinds=[TAG, BADGE, STICKER],
            branch=dataset.branch.name,
            branched_from=dataset.branched_from,
            edge_statuses=ADDED_ATTRIBUTE_CHANGES.edge_statuses,
            max_listed=MAX_LISTED,
        )

        assert changes == [KindNodeChanges(kind=STICKER, node_ids=dataset.sorted_ids("sticker-one"), total=1)]

    async def test_every_node_whose_vertex_has_an_edge_of_the_branch_is_read_once(
        self, repository: KindNodeChangeRepository, dataset: KindNodeChangeDataset
    ) -> None:
        """A new value, a peer added and then removed, an owner set back and a change of the default branch do not count.

        An attribute that the branch added and then removed counts, because its removal leaves an open edge on the branch.
        """
        changes = await repository.get_nodes_changed_on_branch(
            kinds=[TAG, BADGE, STICKER, STAMP],
            branch=dataset.branch.name,
            branched_from=dataset.branched_from,
            edge_statuses=EVERY_NODE_CHANGE.edge_statuses,
            max_listed=MAX_LISTED,
        )

        tags = (
            "tag-branch-peer",
            "tag-branch-peer-removed",
            "tag-branch-deleted",
            "tag-branch-deleted-without-peer",
            "tag-branch-peer-then-deleted",
            "tag-branch-owner",
            "tag-branch-source-of-an-owner",
        )
        assert changes == [
            KindNodeChanges(kind=BADGE, node_ids=dataset.sorted_ids("badge-one", "badge-two"), total=2),
            KindNodeChanges(kind=STAMP, node_ids=dataset.sorted_ids("stamp-one"), total=1),
            KindNodeChanges(kind=STICKER, node_ids=dataset.sorted_ids("sticker-one"), total=1),
            KindNodeChanges(kind=TAG, node_ids=dataset.sorted_ids(*tags), total=len(tags)),
        ]

    @pytest.mark.parametrize("case", EDGE_READ_CASES, ids=lambda case: case.name)
    async def test_read_starts_from_the_nodes_of_the_kinds(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: KindNodeChangeDataset,
        case: EdgeReadCase,
    ) -> None:
        await refresh_planner_statistics(db=db)
        query = KindNodeChangesQuery(
            kinds=[TAG],
            default_branch=default_branch_scope_class.name,
            branched_from=dataset.branched_from,
            changed_on=default_branch_scope_class.name if case.changed_on_default_branch else dataset.branch.name,
            changed_after=dataset.branched_from if case.changed_on_default_branch else None,
            edge_statuses=case.edge_statuses,
            max_listed=MAX_LISTED,
        )

        plan_operators = await explain_plan_operators(db=db, query=query)

        # The edges that any branch wrote since the branch was created do not bound the read, the nodes of the kinds do.
        assert [operator for operator in plan_operators if NODE_KIND_INDEX_SEEK.search(operator)] != [], plan_operators
        assert [
            operator
            for operator in plan_operators
            if "RelationshipIndexSeek" in operator.partition(": ")[0]
            or any(scan in operator.partition(": ")[0] for scan in WHOLE_GRAPH_SCANS)
        ] == [], plan_operators


async def test_merge_is_refused_before_any_write(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    branch, data = await _prepare(
        db=db, default_branch=default_branch, default_branch_renames=False, change=_add_owner_two
    )
    tag_before = await _read_tag(db=db, branch=default_branch, tag_id=data.tag_id)
    expected_text = REFUSAL_TEXT.format(tag_id=data.tag_id)

    with pytest.raises(MergeSchemaChangesRefusedError, match=f"^{re.escape(expected_text)}$"):
        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

    assert await _read_tag(db=db, branch=default_branch, tag_id=data.tag_id) == tag_before
    application = await build_merge_application_repository(db=db).get_latest_merge_application(branch=branch.name)
    assert application is not None
    assert (application.application.status, application.application.error) == (
        SchemaChangeApplicationStatus.REFUSED,
        expected_text,
    )
    await verify_graph(db=db, kinds=[TAG, LABEL, OWNER, *INTERNAL_SCHEMA_NODE_KINDS])


@pytest.mark.parametrize("case", MERGED_CASES, ids=lambda case: case.name)
async def test_merge_keeps_the_change(
    case: MergedCase,
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    branch, data = await _prepare(
        db=db, default_branch=default_branch, default_branch_renames=case.default_branch_renames, change=case.change
    )

    await merge_with_the_components_of_a_merge(
        compare_before_merge=True,
        db=db,
        branch=branch,
        default_branch=default_branch,
        dependency_provider=dependency_provider,
        user_id=USER_ID,
    )

    registry.schema.set_schema_branch(
        name=default_branch.name, schema=await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    )
    assert await _read_tag(db=db, branch=default_branch, tag_id=data.tag_id) == case.expected_tag(data)
    await verify_graph(db=db, kinds=[TAG, LABEL, OWNER, *INTERNAL_SCHEMA_NODE_KINDS])


async def test_merge_keeps_an_attribute_that_the_default_branch_removed_off_the_nodes_of_the_kind_that_the_branch_renamed(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    branch, data = await _prepare(
        db=db, default_branch=default_branch, default_branch_renames=False, change=_remove_color, tag_color="blue"
    )
    created_on_branch = await create_and_save(db=db, branch=branch, schema=LABEL, name="tag-two", color="green")
    created_on_default_branch = await create_and_save(db=db, branch=default_branch, schema=TAG, name="tag-three")

    await merge_with_the_components_of_a_merge(
        compare_before_merge=True,
        db=db,
        branch=branch,
        default_branch=default_branch,
        dependency_provider=dependency_provider,
        user_id=USER_ID,
    )

    registry.schema.set_schema_branch(
        name=default_branch.name, schema=await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    )
    tags = {
        tag_id: await _read_tag(db=db, branch=default_branch, tag_id=tag_id)
        for tag_id in (data.tag_id, created_on_branch.id, created_on_default_branch.id)
    }
    assert tags == {
        data.tag_id: {"kind": LABEL, "name": "tag-one", "owners": [data.owner_one_id]},
        created_on_branch.id: {"kind": LABEL, "name": "tag-two", "owners": []},
        created_on_default_branch.id: {"kind": LABEL, "name": "tag-three", "owners": []},
    }
    assert {
        tag_id: await active_value_labels(
            db=db, node_id=tag_id, attribute_name="color", branch_name=default_branch.name
        )
        for tag_id in tags
    } == {tag_id: [] for tag_id in tags}
    await verify_graph(db=db, kinds=[TAG, LABEL, OWNER, *INTERNAL_SCHEMA_NODE_KINDS])


async def test_merge_is_refused_when_the_default_branch_changed_a_node_of_a_kind_inheriting_from_a_generic_that_the_branch_renamed(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    """The migration of the generic's rename moves the tag to a new vertex, which the new peer would not reach."""
    await store_default_branch_schema(db=db, default_branch=default_branch)
    marking = kind_definition("Marking", attributes=[COLOR])
    tag = kind_definition("Tag", attributes=[NAME], relationships=[OWNERS], inherit_from=["TestingMarking"])
    await load_schema_file(
        db=db,
        branch=default_branch,
        schema_file=schema_file(kind_definition("Owner", attributes=[NAME]), tag, generics=[marking]),
    )
    owner_one = await create_and_save(db=db, branch=default_branch, schema=OWNER, name="owner-one")
    owner_two = await create_and_save(db=db, branch=default_branch, schema=OWNER, name="owner-two")
    tag_node = await create_and_save(db=db, branch=default_branch, schema=TAG, name="tag-one", owners=[owner_one])
    branch = await create_branch(branch_name=BRANCH_NAME, db=db)
    marking_schema = registry.schema.get_schema_branch(name=branch.name).get(name="TestingMarking", duplicate=False)
    emblem = {
        **marking,
        "name": "Emblem",
        "id": marking_schema.get_id(),
        "attributes": [{**COLOR, "id": marking_schema.get_attribute("color").get_id()}],
    }
    await load_schema_file(
        db=db, branch=branch, schema_file=schema_file({**tag, "inherit_from": ["TestingEmblem"]}, generics=[emblem])
    )
    await _add_owner_two(
        db=db,
        branch=default_branch,
        data=TagData(tag_id=tag_node.id, owner_one_id=owner_one.id, owner_two_id=owner_two.id),
    )
    tag_before = await _read_tag(db=db, branch=default_branch, tag_id=tag_node.id)
    expected_text = (
        "The branch renamed the kind 'TestingMarking' to 'TestingEmblem', and the default branch deleted, added an "
        f"attribute to or changed the peers of 1 node of that kind ({tag_node.id}). Make the branch's changes again on "
        "a new branch without the rename."
    )

    with pytest.raises(MergeSchemaChangesRefusedError, match=f"^{re.escape(expected_text)}$"):
        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

    assert await _read_tag(db=db, branch=default_branch, tag_id=tag_node.id) == tag_before
