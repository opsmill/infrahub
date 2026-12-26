"""Diff, merge and rebase of each holder of owners, for the same scenarios.

Each test runs one scenario on the holders that no other test of this package covers for that scenario.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from structlog.testing import capture_logs

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.changelog.builder import build_diff_changelog_collector
from infrahub.core.constants import DiffAction, MetadataOptions
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.diff.model.path import BranchTrackingId, ConflictSelection
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.node.create import create_node
from infrahub.core.ownership.fields import OWNERS_CHANGELOG_KIND
from infrahub.core.ownership.models import (
    NODE_HOLDER,
    NODE_SOURCES_HOLDER,
    NODE_TARGET_HOLDER,
    NODE_TARGET_SOURCES_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
    OwnerOrigin,
    ResolvedOwnership,
)
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.ownership.resolution import resolve_field_ownership
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.exceptions import MergeConflictsUnresolvedError, ValidationError
from tests.component.core.rebase.helpers import USER_ID, build_context, build_orchestrator, replace_collaborators
from tests.helpers.branch_rebase import rebase_branch_graph
from tests.helpers.ownership import (
    OWNERS_FIELD,
    SOURCES_FIELD,
    TARGET_OWNERS_FIELD,
    OwnerDataset,
    read_owners,
    resolve_owners,
    set_owners,
)

from ..get_one_node import get_one_diff_node
from ._ownership import (
    OWNER_EDGE_TYPES,
    PROFILE_DEVICE_NAME,
    SET_EDGE_TYPES,
    count_active_holder_edges,
    holder_edges,
    merge,
    merge_without_conflict_check,
    profile_with_device,
    rebase_with_conflict_check,
    update_diff,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fast_depends import Provider

    from infrahub.core.changelog.models import NodeChangelog
    from infrahub.core.diff.model.path import EnrichedDiffProperty, EnrichedDiffRoot
    from infrahub.core.diff.repository.repository import DiffRepository
    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.rebase.protocols import SchemaGate
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder

Names = tuple[str, ...] | None
"""Group names. None is inherit, an empty tuple is "no owner"."""

ALL_EDGE_TYPES = (*OWNER_EDGE_TYPES, *SET_EDGE_TYPES)

Changelog = tuple[str, Any, Any]
"""The name of the changed field or property, its previous value and its new value."""


def _field(kind: str, field_name: str, target: bool = False) -> HolderKey:
    schema = registry.schema.get(name=kind, branch=registry.default_branch, duplicate=False)
    holder = HolderKey.for_field(schema=schema, field_name=field_name, given=target)
    assert holder is not None
    return holder


class OwnerListHolder:
    """A list of owners that the owner writer replaces as a whole."""

    single = False
    """True when the holder keeps one owner at most."""

    no_owner = True
    """True when the holder can store the "no owner" state."""

    property_type = DatabaseEdgeType.HAS_OWNER

    def __init__(self, name: str, node_name: str, field_name: str, holder: HolderKey | tuple[str, str, bool]) -> None:
        self.name = name
        self.node_name = node_name
        self.field_name = field_name
        self._holder = holder

    def __repr__(self) -> str:
        return self.name

    @property
    def set_edges(self) -> int:
        """Return the number of edges from the node to a lineage set that the holder needs for a state that is not inherit."""
        return 1 if self.holder.vertex in {HolderVertex.FIELD_SET, HolderVertex.TARGET_SET} else 0

    @property
    def holder(self) -> HolderKey:
        if isinstance(self._holder, HolderKey):
            return self._holder
        return _field(*self._holder)

    async def prepare(self, db: InfrahubDatabase, default_branch: Branch, dataset: OwnerDataset, start: Names) -> str:
        """Write the first state on the default branch and return the ID of the node of the holder."""
        node_id = dataset.ids[self.node_name]
        await self.write(db=db, branch=default_branch, dataset=dataset, node_id=node_id, names=start)
        return node_id

    async def write(
        self, db: InfrahubDatabase, branch: Branch, dataset: OwnerDataset, node_id: str, names: Names
    ) -> None:
        await set_owners(db=db, branch=branch, node_id=node_id, owner_ids=dataset.owners(names), holder=self.holder)

    async def read(self, db: InfrahubDatabase, branch: Branch, node_id: str) -> tuple[str, ...] | None:
        return await read_owners(db=db, branch=branch, node_id=node_id, holder=self.holder)

    def diff_property(self, diff: EnrichedDiffRoot, node_id: str) -> EnrichedDiffProperty:
        node = get_one_diff_node(diff_root=diff, node_uuid=node_id)
        return node.get_attribute(name=self.field_name).get_property(property_type=self.property_type)

    def diff_value(self, dataset: OwnerDataset, names: Names) -> str | None:
        return dataset.owner_list(names)

    def changelog(self, changelogs: Sequence[tuple[DiffAction, NodeChangelog]], node_id: str) -> Changelog | None:
        attributes = _changelog_of(changelogs=changelogs, node_id=node_id).get("attributes", {})
        if self.field_name not in attributes:
            return None
        entry = attributes[self.field_name]
        assert (entry["kind"], entry["properties"]) == (OWNERS_CHANGELOG_KIND, {})
        return (self.field_name, entry["value_previous"], entry["value"])

    def expected_changelog(self, dataset: OwnerDataset, before: Names, after: Names) -> Changelog:
        return (self.field_name, dataset.owner_list(before), dataset.owner_list(after))


class SourcesHolder(OwnerListHolder):
    no_owner = False
    property_type = DatabaseEdgeType.HAS_SOURCE


class ProfileHolder(OwnerListHolder):
    """Owners that a device profile gives. A device of the rack `rack-a` uses the profile."""

    async def prepare(self, db: InfrahubDatabase, default_branch: Branch, dataset: OwnerDataset, start: Names) -> str:
        profile_id, _ = await profile_with_device(db=db, dataset=dataset)
        await self.write(db=db, branch=default_branch, dataset=dataset, node_id=profile_id, names=start)
        return profile_id

    async def read(self, db: InfrahubDatabase, branch: Branch, node_id: str) -> tuple[str, ...] | None:
        """Return the owners that the profile gives, and check that its device takes the owners from the profile."""
        owner_ids = await super().read(db=db, branch=branch, node_id=node_id)
        if owner_ids:
            devices = await NodeManager.query(
                db=db, schema="TestDevice", branch=branch, filters={"name__value": PROFILE_DEVICE_NAME}
            )
            assert len(devices) == 1
            resolved = await self._resolve_device(db=db, branch=branch, profile_id=node_id, device_id=devices[0].id)
            assert (resolved.owner_ids, resolved.origin, resolved.origin_node_id) == (
                owner_ids,
                OwnerOrigin.PROFILE,
                node_id,
            )
        return owner_ids

    async def _resolve_device(
        self, db: InfrahubDatabase, branch: Branch, profile_id: str, device_id: str
    ) -> ResolvedOwnership:
        node_ownership = await resolve_owners(db=db, branch=branch, node_id=device_id)
        if isinstance(self._holder, HolderKey):
            return node_ownership
        kind, field_name, _ = self._holder
        stored = await OwnershipRepository(db=db, branch=branch, at=None).read(
            node_ids=[device_id, profile_id], attributes=True
        )
        return resolve_field_ownership(
            node=stored[device_id],
            holder=_field(kind=kind, field_name=field_name),
            profiles={profile_id: stored[profile_id]},
            node_ownership=node_ownership,
        )


class ProfileSourcesHolder(ProfileHolder):
    """Sources that a device profile gives, which Infrahub stores on each device instead of reading them through it."""

    no_owner = False
    property_type = DatabaseEdgeType.HAS_SOURCE

    @property
    def holder(self) -> HolderKey:
        return super().holder.sources()

    async def read(self, db: InfrahubDatabase, branch: Branch, node_id: str) -> tuple[str, ...] | None:
        return await read_owners(db=db, branch=branch, node_id=node_id, holder=self.holder)


class TemplateCopyHolder(OwnerListHolder):
    """Own owners of a site, which start as a copy of the owners that its object template gives."""

    async def prepare(self, db: InfrahubDatabase, default_branch: Branch, dataset: OwnerDataset, start: Names) -> str:
        assert start is not None, "a template that inherits gives no owners to copy"
        template = await Node.init(db=db, schema="TemplateTestSite")
        await template.new(db=db, template_name="emea-site")
        await template.save(db=db)
        await set_owners(
            db=db,
            branch=default_branch,
            node_id=template.id,
            owner_ids=dataset.owners(start),
            holder=NODE_TARGET_HOLDER,
        )
        site = await create_node(
            data={"name": "site-a", "object_template": {"id": template.id}},
            db=db,
            branch=default_branch,
            schema=registry.schema.get_node_schema(name="TestSite", branch=default_branch),
        )
        stored = await OwnershipRepository(db=db, branch=default_branch, at=None).read(node_ids=[site.id])
        assert stored[site.id].get(NODE_HOLDER).template_id == template.id
        return site.id

    async def read(self, db: InfrahubDatabase, branch: Branch, node_id: str) -> tuple[str, ...] | None:
        """Return the owners of the site, and check that the write or the merge before the read closed the mark."""
        stored = await OwnershipRepository(db=db, branch=branch, at=None).read(node_ids=[node_id])
        state = stored[node_id].get(NODE_HOLDER)
        assert state.template_id is None
        return state.owner_ids


class AttributeOwnersHolder(OwnerListHolder):
    """Own owners of the attribute `name`, which the changelog records as a property of the attribute."""

    single_property = "owner"
    list_property = "owners"

    def changelog(self, changelogs: Sequence[tuple[DiffAction, NodeChangelog]], node_id: str) -> Changelog | None:
        attribute = _changelog_of(changelogs=changelogs, node_id=node_id).get("attributes", {}).get("name")
        properties = {} if attribute is None else attribute["properties"]
        if not properties:
            return None
        assert len(properties) == 1, properties
        name, entry = next(iter(properties.items()))
        return (name, entry["value_previous"], entry["value"])

    def expected_changelog(self, dataset: OwnerDataset, before: Names, after: Names) -> Changelog:
        if all(names is None or len(names) == 1 for names in (before, after)):
            ids = [None if names is None else dataset.ids[names[0]] for names in (before, after)]
            return (self.single_property, ids[0], ids[1])
        return (self.list_property, dataset.owner_list(before), dataset.owner_list(after))


class AttributeSourcesHolder(AttributeOwnersHolder):
    """Sources of the attribute `name`, which the changelog records as a property of the attribute."""

    no_owner = False
    property_type = DatabaseEdgeType.HAS_SOURCE
    single_property = "source"
    list_property = "sources"


class AttributeSourcePropertyHolder(AttributeSourcesHolder):
    """The `source` property of the attribute `name`, written by the save of the node."""

    single = True

    async def write(
        self, db: InfrahubDatabase, branch: Branch, dataset: OwnerDataset, node_id: str, names: Names
    ) -> None:
        node = await NodeManager.get_one(
            db=db, branch=branch, id=node_id, include_metadata=MetadataOptions.SOURCE, raise_on_error=True
        )
        if names:
            node.get_attribute(name="name").source = dataset.ids[names[0]]
        else:
            node.get_attribute(name="name").clear_source()
        await node.save(db=db)


class RelationshipSourcesHolder(SourcesHolder):
    """Sources of the relationship `rack` of a device, on the set that holds the owners of the relationship."""

    @property
    def holder(self) -> HolderKey:
        return super().holder.sources()

    @property
    def set_edges(self) -> int:
        return 1


class AttributeOwnerPropertyHolder(AttributeOwnersHolder):
    """The `owner` property of the attribute `name`, written by the save of the node."""

    single = True
    no_owner = False

    async def write(
        self, db: InfrahubDatabase, branch: Branch, dataset: OwnerDataset, node_id: str, names: Names
    ) -> None:
        node = await NodeManager.get_one(
            db=db, branch=branch, id=node_id, include_metadata=MetadataOptions.OWNER, raise_on_error=True
        )
        if names:
            node.get_attribute(name="name").owner = dataset.ids[names[0]]
        else:
            node.get_attribute(name="name").clear_owner()
        await node.save(db=db)


def _changelog_of(changelogs: Sequence[tuple[DiffAction, NodeChangelog]], node_id: str) -> dict[str, Any]:
    matching = [changelog.model_dump() for _, changelog in changelogs if changelog.node_id == node_id]
    assert len(matching) <= 1
    return matching[0] if matching else {}


NODE = OwnerListHolder(name="node", node_name="tenant-a", field_name=OWNERS_FIELD, holder=NODE_HOLDER)
ATTRIBUTE = AttributeOwnersHolder(
    name="attribute",
    node_name="tenant-a",
    field_name="name",
    holder=HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="name"),
)
RELATIONSHIP_ONE = OwnerListHolder(
    name="relationship_of_cardinality_one",
    node_name="device-a",
    field_name="rack__owners",
    holder=("TestDevice", "rack", False),
)
RELATIONSHIP_MANY = OwnerListHolder(
    name="relationship_of_cardinality_many",
    node_name="rack-a",
    field_name="children__owners",
    holder=("TestRack", "children", False),
)
PROFILE = ProfileHolder(name="profile", node_name="", field_name=TARGET_OWNERS_FIELD, holder=NODE_TARGET_HOLDER)
PROFILE_ATTRIBUTE = ProfileHolder(
    name="profile_attribute",
    node_name="",
    field_name="name__target_owners",
    holder=("TestDevice", "name", True),
)
PROFILE_RELATIONSHIP = ProfileHolder(
    name="profile_relationship",
    node_name="",
    field_name="rack__target_owners",
    holder=("TestDevice", "rack", True),
)
TEMPLATE_COPY = TemplateCopyHolder(name="template_copy", node_name="", field_name=OWNERS_FIELD, holder=NODE_HOLDER)
SOURCES = SourcesHolder(name="sources", node_name="tenant-a", field_name=SOURCES_FIELD, holder=NODE_SOURCES_HOLDER)
ATTRIBUTE_OWNER_PROPERTY = AttributeOwnerPropertyHolder(
    name="attribute_owner_property",
    node_name="tenant-a",
    field_name="name",
    holder=HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="name"),
)
ATTRIBUTE_SOURCES = AttributeSourcesHolder(
    name="attribute_sources",
    node_name="tenant-a",
    field_name="name",
    holder=HolderKey(vertex=HolderVertex.ATTRIBUTE, holds=HolderList.SOURCES, attribute="name"),
)
ATTRIBUTE_SOURCE_PROPERTY = AttributeSourcePropertyHolder(
    name="attribute_source_property",
    node_name="tenant-a",
    field_name="name",
    holder=HolderKey(vertex=HolderVertex.ATTRIBUTE, holds=HolderList.SOURCES, attribute="name"),
)
RELATIONSHIP_SOURCES = RelationshipSourcesHolder(
    name="relationship_sources",
    node_name="device-a",
    field_name="rack__sources",
    holder=("TestDevice", "rack", False),
)
FIELD_SOURCES_HOLDERS = [ATTRIBUTE_SOURCES, RELATIONSHIP_SOURCES]
PROFILE_SOURCES = ProfileSourcesHolder(
    name="profile_sources", node_name="", field_name="node_metadata__target_sources", holder=NODE_TARGET_SOURCES_HOLDER
)
PROFILE_ATTRIBUTE_SOURCES = ProfileSourcesHolder(
    name="profile_attribute_sources",
    node_name="",
    field_name="name__target_sources",
    holder=("TestDevice", "name", True),
)
PROFILE_RELATIONSHIP_SOURCES = ProfileSourcesHolder(
    name="profile_relationship_sources",
    node_name="",
    field_name="rack__target_sources",
    holder=("TestDevice", "rack", True),
)
TARGET_SOURCES_HOLDERS = [PROFILE_SOURCES, PROFILE_ATTRIBUTE_SOURCES, PROFILE_RELATIONSHIP_SOURCES]
SET_SOURCES_HOLDERS = [*FIELD_SOURCES_HOLDERS, PROFILE_RELATIONSHIP_SOURCES]
"""Source lists whose first source on a branch can create the vertex that holds them."""

# The owner code does not read the cardinality of a relationship field, so only the conflict scenario holds both.
ALL_HOLDERS = [
    NODE,
    ATTRIBUTE,
    RELATIONSHIP_ONE,
    PROFILE,
    PROFILE_ATTRIBUTE,
    PROFILE_RELATIONSHIP,
    TEMPLATE_COPY,
    SOURCES,
    ATTRIBUTE_OWNER_PROPERTY,
    *FIELD_SOURCES_HOLDERS,
    ATTRIBUTE_SOURCE_PROPERTY,
    *TARGET_SOURCES_HOLDERS,
]

START: Names = ("dc-emea",)
OTHER: Names = ("security",)


def _branch_change(holder: OwnerListHolder) -> tuple[str, ...]:
    return ("network-emea",) if holder.single else ("dc-emea", "network-emea")


def _params(holders: list[OwnerListHolder]) -> list[Any]:
    return [pytest.param(holder, id=holder.name) for holder in holders]


def _edge_count(names: Names) -> int:
    """Return the number of active owner edges that a holder needs for this state."""
    if names is None:
        return 0
    return len(names) or 1


async def _merge_changelogs(
    db: InfrahubDatabase, default_branch: Branch, branch: Branch, diff: EnrichedDiffRoot
) -> Sequence[tuple[DiffAction, NodeChangelog]]:
    """Merge the branch and return the changelogs that the merge of this diff records on the default branch."""
    merge_at = Timestamp()
    await merge(db=db, branch=branch, at=merge_at)
    return await build_diff_changelog_collector(
        diff=diff, db=db, branch=default_branch, merge_at=merge_at
    ).collect_changelogs()


S1_HOLDERS = [
    ATTRIBUTE,
    RELATIONSHIP_ONE,
    PROFILE,
    PROFILE_ATTRIBUTE,
    PROFILE_RELATIONSHIP,
    TEMPLATE_COPY,
    *FIELD_SOURCES_HOLDERS,
    ATTRIBUTE_SOURCE_PROPERTY,
    *TARGET_SOURCES_HOLDERS,
]


@pytest.mark.parametrize("holder", _params(S1_HOLDERS))
async def test_owner_change_on_a_branch_is_merged_with_its_changelog(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
) -> None:
    after = _branch_change(holder)
    node_id = await holder.prepare(db=db, default_branch=default_branch, dataset=dataset, start=START)
    branch = await create_branch(db=db, branch_name="owner-change")
    await holder.write(db=db, branch=branch, dataset=dataset, node_id=node_id, names=after)

    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    owners = holder.diff_property(diff=diff, node_id=node_id)
    assert (owners.previous_value, owners.new_value, owners.action, owners.conflict) == (
        holder.diff_value(dataset=dataset, names=START),
        holder.diff_value(dataset=dataset, names=after),
        DiffAction.UPDATED,
        None,
    )
    assert diff.get_all_conflicts() == {}

    changelogs = await _merge_changelogs(db=db, default_branch=default_branch, branch=branch, diff=diff)

    for read_branch in (default_branch, branch):
        assert await holder.read(db=db, branch=read_branch, node_id=node_id) == dataset.owners(after)
    assert await count_active_holder_edges(db=db, branch=default_branch, node_id=node_id) == _edge_count(after)
    assert holder.changelog(changelogs=changelogs, node_id=node_id) == holder.expected_changelog(
        dataset=dataset, before=START, after=after
    )
    await verify_graph(db=db)


async def _same_change_on_both_branches(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
) -> tuple[str, Branch, EnrichedDiffRoot]:
    """Make the same owner change on the default branch and on a new branch, and return the node, the branch and its diff."""
    after = _branch_change(holder)
    node_id = await holder.prepare(db=db, default_branch=default_branch, dataset=dataset, start=START)
    branch = await create_branch(db=db, branch_name="same-change")
    await holder.write(db=db, branch=default_branch, dataset=dataset, node_id=node_id, names=after)
    await holder.write(db=db, branch=branch, dataset=dataset, node_id=node_id, names=after)
    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    return node_id, branch, diff


@pytest.mark.parametrize("holder", _params(ALL_HOLDERS))
async def test_same_owner_change_on_both_branches_gives_no_conflict_and_the_merge_changes_nothing(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
) -> None:
    after = _branch_change(holder)
    node_id, branch, diff = await _same_change_on_both_branches(
        db=db, default_branch=default_branch, diff_repository=diff_repository, dataset=dataset, holder=holder
    )

    owners = holder.diff_property(diff=diff, node_id=node_id)
    assert (owners.previous_value, owners.new_value, owners.action, owners.conflict) == (
        holder.diff_value(dataset=dataset, names=START),
        holder.diff_value(dataset=dataset, names=after),
        DiffAction.UPDATED,
        None,
    )
    assert diff.get_all_conflicts() == {}
    edges_before_merge = await holder_edges(db=db, branch=default_branch, node_id=node_id)

    await merge(db=db, branch=branch)

    assert await holder_edges(db=db, branch=default_branch, node_id=node_id) == edges_before_merge
    for read_branch in (default_branch, branch):
        assert await holder.read(db=db, branch=read_branch, node_id=node_id) == dataset.owners(after)
    await verify_graph(db=db)


@pytest.mark.parametrize("holder", _params(ALL_HOLDERS))
async def test_merge_of_the_same_owner_change_on_both_branches_records_no_owner_change(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
) -> None:
    node_id, branch, diff = await _same_change_on_both_branches(
        db=db, default_branch=default_branch, diff_repository=diff_repository, dataset=dataset, holder=holder
    )

    changelogs = await _merge_changelogs(db=db, default_branch=default_branch, branch=branch, diff=diff)

    assert holder.changelog(changelogs=changelogs, node_id=node_id) is None


S3_HOLDERS = [
    ATTRIBUTE,
    RELATIONSHIP_MANY,
    PROFILE,
    PROFILE_ATTRIBUTE,
    PROFILE_RELATIONSHIP,
    TEMPLATE_COPY,
    SOURCES,
    ATTRIBUTE_OWNER_PROPERTY,
    *FIELD_SOURCES_HOLDERS,
    ATTRIBUTE_SOURCE_PROPERTY,
    *TARGET_SOURCES_HOLDERS,
]


def _selection_params() -> list[Any]:
    params = []
    for holder in S3_HOLDERS:
        for selection, name in (
            (ConflictSelection.DIFF_BRANCH, "branch_selected"),
            (ConflictSelection.BASE_BRANCH, "default_branch_selected"),
        ):
            params.append(pytest.param(holder, selection, OTHER, id=f"{holder.name}-{name}"))
            if holder is RELATIONSHIP_MANY:
                params.append(pytest.param(holder, selection, (), id=f"{holder.name}-{name}-no_owner_on_default"))
    return params


async def _merge_selected_conflict(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
    selection: ConflictSelection,
    other: Names,
) -> tuple[str, Branch, Sequence[tuple[DiffAction, NodeChangelog]]]:
    """Make different owner changes on both branches, select one side of the conflict and merge.

    Return the node, the branch and the changelogs of the merge.
    """
    after = _branch_change(holder)
    node_id = await holder.prepare(db=db, default_branch=default_branch, dataset=dataset, start=START)
    branch = await create_branch(db=db, branch_name="different-change")
    await holder.write(db=db, branch=default_branch, dataset=dataset, node_id=node_id, names=other)
    await holder.write(db=db, branch=branch, dataset=dataset, node_id=node_id, names=after)

    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    owners = holder.diff_property(diff=diff, node_id=node_id)
    assert (owners.previous_value, owners.new_value) == (
        holder.diff_value(dataset=dataset, names=START),
        holder.diff_value(dataset=dataset, names=after),
    )
    conflict = owners.conflict
    assert conflict is not None
    assert (conflict.base_branch_value, conflict.diff_branch_value) == (
        holder.diff_value(dataset=dataset, names=other),
        holder.diff_value(dataset=dataset, names=after),
    )
    assert [found.uuid for found in diff.get_all_conflicts().values()] == [conflict.uuid]
    await diff_repository.update_conflict_by_id(conflict_id=conflict.uuid, selection=selection)
    diff = await diff_repository.get_one(diff_branch_name=branch.name, diff_id=diff.uuid)

    changelogs = await _merge_changelogs(db=db, default_branch=default_branch, branch=branch, diff=diff)
    return node_id, branch, changelogs


@pytest.mark.parametrize(("holder", "selection", "other"), _selection_params())
async def test_different_owner_changes_on_both_branches_conflict_and_the_merge_applies_the_selection(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
    selection: ConflictSelection,
    other: Names,
) -> None:
    after = _branch_change(holder)
    node_id, branch, changelogs = await _merge_selected_conflict(
        db=db,
        default_branch=default_branch,
        diff_repository=diff_repository,
        dataset=dataset,
        holder=holder,
        selection=selection,
        other=other,
    )

    merged = after if selection is ConflictSelection.DIFF_BRANCH else other
    assert await holder.read(db=db, branch=default_branch, node_id=node_id) == dataset.owners(merged)
    assert await holder.read(db=db, branch=branch, node_id=node_id) == dataset.owners(after)
    assert await count_active_holder_edges(db=db, branch=default_branch, node_id=node_id) == _edge_count(merged)
    assert (
        await count_active_holder_edges(db=db, branch=default_branch, node_id=node_id, edge_types=SET_EDGE_TYPES)
        == holder.set_edges
    )
    assert holder.changelog(changelogs=changelogs, node_id=node_id) == (
        holder.expected_changelog(dataset=dataset, before=START, after=after)
        if selection is ConflictSelection.DIFF_BRANCH
        else None
    )
    await verify_graph(db=db)


@pytest.mark.parametrize("holder", _params(ALL_HOLDERS))
async def test_rebase_keeps_the_owners_of_the_branch_after_a_conflict_resolved_for_the_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    dependency_provider: Provider,
    memory_cache: MemoryCache,
    workflow_recorder: WorkflowRecorder,
    holder: OwnerListHolder,
) -> None:
    """The rebase hides on the branch the owners that the default branch added, so the branch keeps its own list."""
    after = _branch_change(holder)
    node_id = await holder.prepare(db=db, default_branch=default_branch, dataset=dataset, start=START)
    branch = await create_branch(db=db, branch_name="rebase-conflict")
    await holder.write(db=db, branch=default_branch, dataset=dataset, node_id=node_id, names=OTHER)
    await holder.write(db=db, branch=branch, dataset=dataset, node_id=node_id, names=after)
    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    conflict_paths = list(diff.get_all_conflicts())
    assert len(conflict_paths) == 1
    conflict = holder.diff_property(diff=diff, node_id=node_id).conflict
    assert conflict is not None
    assert diff.get_all_conflicts()[conflict_paths[0]].uuid == conflict.uuid

    with pytest.raises(ValidationError, match="Resolve these conflicts in favor of the branch"):
        await rebase_with_conflict_check(
            db=db, default_branch=default_branch, branch=branch, dependency_provider=dependency_provider
        )
    await diff_repository.update_conflict_by_id(conflict_id=conflict.uuid, selection=ConflictSelection.DIFF_BRANCH)
    await rebase_with_conflict_check(
        db=db, default_branch=default_branch, branch=branch, dependency_provider=dependency_provider
    )

    rebased_branch = await Branch.get_by_name(db=db, name=branch.name)
    assert rebased_branch.branched_from != branch.branched_from
    assert await holder.read(db=db, branch=rebased_branch, node_id=node_id) == dataset.owners(after)
    assert await holder.read(db=db, branch=default_branch, node_id=node_id) == dataset.owners(OTHER)


class GateBeforeAnotherSelection:
    """A gate after which every conflict of the branch gets another selection, as when a user saves one while the rebase waits."""

    def __init__(
        self, *, gate: SchemaGate, diff_repository: DiffRepository, branch_name: str, selection: ConflictSelection
    ) -> None:
        self.gate = gate
        self.diff_repository = diff_repository
        self.branch_name = branch_name
        self.selection = selection

    async def check(self, *, merge_at: Timestamp, user_id: str) -> MergeSchemaGateResult:
        result = await self.gate.check(merge_at=merge_at, user_id=user_id)
        conflicts = self.diff_repository.get_all_conflicts_with_level_for_diff(
            diff_branch_name=self.branch_name, tracking_id=BranchTrackingId(name=self.branch_name)
        )
        for conflict_id in [conflict.uuid async for _, _, conflict in conflicts]:
            await self.diff_repository.update_conflict_by_id(conflict_id=conflict_id, selection=self.selection)
        return result


@pytest.mark.parametrize("holder", _params([NODE, RELATIONSHIP_MANY, SOURCES]))
async def test_rebase_keeps_the_owners_of_the_branch_when_another_selection_is_saved_after_its_checks(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    memory_cache: MemoryCache,
    workflow_recorder: WorkflowRecorder,
    holder: OwnerListHolder,
) -> None:
    after = _branch_change(holder)
    node_id = await holder.prepare(db=db, default_branch=default_branch, dataset=dataset, start=START)
    branch = await create_branch(db=db, branch_name="selection-after-checks")
    await holder.write(db=db, branch=default_branch, dataset=dataset, node_id=node_id, names=OTHER)
    await holder.write(db=db, branch=branch, dataset=dataset, node_id=node_id, names=after)
    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    conflict = holder.diff_property(diff=diff, node_id=node_id).conflict
    assert conflict is not None
    await diff_repository.update_conflict_by_id(conflict_id=conflict.uuid, selection=ConflictSelection.DIFF_BRANCH)
    orchestrator = await build_orchestrator(db=db, default_branch=default_branch, branch=branch, cache=memory_cache)
    orchestrator = replace_collaborators(
        orchestrator,
        schema_gate=GateBeforeAnotherSelection(
            gate=orchestrator.schema_gate,
            diff_repository=diff_repository,
            branch_name=branch.name,
            selection=ConflictSelection.BASE_BRANCH,
        ),
    )

    branched_from = branch.branched_from

    await orchestrator.rebase(context=build_context(default_branch=default_branch), user_id=USER_ID)

    rebased_branch = await Branch.get_by_name(db=db, name=branch.name)
    assert rebased_branch.branched_from != branched_from
    assert await holder.read(db=db, branch=rebased_branch, node_id=node_id) == dataset.owners(after)
    assert await holder.read(db=db, branch=default_branch, node_id=node_id) == dataset.owners(OTHER)


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=(
        "a rebase moves the deleted owner edge of the branch to the time of the rebase, so the merge closes an owner "
        "that the default branch adds again after the rebase"
    ),
)
async def test_owner_that_the_default_branch_adds_again_after_a_rebase_stays_after_the_merge(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    dependency_provider: Provider,
    memory_cache: MemoryCache,
    workflow_recorder: WorkflowRecorder,
) -> None:
    node_id = await NODE.prepare(db=db, default_branch=default_branch, dataset=dataset, start=START)
    branch = await create_branch(db=db, branch_name="rebase-add-back")
    await NODE.write(db=db, branch=branch, dataset=dataset, node_id=node_id, names=())
    await NODE.write(db=db, branch=default_branch, dataset=dataset, node_id=node_id, names=())
    await rebase_with_conflict_check(
        db=db, default_branch=default_branch, branch=branch, dependency_provider=dependency_provider
    )
    await NODE.write(db=db, branch=default_branch, dataset=dataset, node_id=node_id, names=START)
    branch = await Branch.get_by_name(db=db, name=branch.name)
    await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)

    await merge(db=db, branch=branch)

    assert await NODE.read(db=db, branch=default_branch, node_id=node_id) == dataset.owners(START)


@dataclass
class RemovalTestCase:
    name: str
    start: Names
    after: Names
    action: DiffAction


REMOVAL_TEST_CASES: list[RemovalTestCase] = [
    RemovalTestCase(
        name="owner_removed", start=("dc-emea", "network-emea"), after=("network-emea",), action=DiffAction.UPDATED
    ),
    RemovalTestCase(name="no_owner_set", start=("dc-emea",), after=(), action=DiffAction.UPDATED),
    RemovalTestCase(name="inherit_set", start=("dc-emea",), after=None, action=DiffAction.REMOVED),
    RemovalTestCase(name="no_owner_replaced", start=(), after=START, action=DiffAction.UPDATED),
]
S6_HOLDERS = [
    RELATIONSHIP_ONE,
    PROFILE_ATTRIBUTE,
    PROFILE_RELATIONSHIP,
    TEMPLATE_COPY,
    SOURCES,
    ATTRIBUTE_OWNER_PROPERTY,
    *FIELD_SOURCES_HOLDERS,
    ATTRIBUTE_SOURCE_PROPERTY,
    *TARGET_SOURCES_HOLDERS,
]
OWNER_REMOVED_HOLDERS = [ATTRIBUTE, PROFILE]
"""Holders with a list of owners that run only the removal of one owner of several."""


def _removal_params() -> list[Any]:
    """Return the removal cases that each holder can store."""
    params = [
        pytest.param(holder, REMOVAL_TEST_CASES[0], id=f"{holder.name}-{REMOVAL_TEST_CASES[0].name}")
        for holder in OWNER_REMOVED_HOLDERS
    ]
    for holder in S6_HOLDERS:
        for test_case in REMOVAL_TEST_CASES:
            if () in {test_case.start, test_case.after} and not holder.no_owner:
                continue
            if test_case.name == "owner_removed" and holder.single:
                continue
            params.append(pytest.param(holder, test_case, id=f"{holder.name}-{test_case.name}"))
    return params


@pytest.mark.parametrize(("holder", "test_case"), _removal_params())
async def test_owner_removal_on_a_branch_is_merged(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
    test_case: RemovalTestCase,
) -> None:
    node_id = await holder.prepare(db=db, default_branch=default_branch, dataset=dataset, start=test_case.start)
    branch = await create_branch(db=db, branch_name="owner-removal")
    await holder.write(db=db, branch=branch, dataset=dataset, node_id=node_id, names=test_case.after)

    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    owners = holder.diff_property(diff=diff, node_id=node_id)
    assert (owners.previous_value, owners.new_value, owners.action, owners.conflict) == (
        holder.diff_value(dataset=dataset, names=test_case.start),
        holder.diff_value(dataset=dataset, names=test_case.after),
        test_case.action,
        None,
    )

    changelogs = await _merge_changelogs(db=db, default_branch=default_branch, branch=branch, diff=diff)

    assert [(action, changelog.node_id) for action, changelog in changelogs] == [(DiffAction.UPDATED, node_id)]
    for read_branch in (default_branch, branch):
        assert await holder.read(db=db, branch=read_branch, node_id=node_id) == dataset.owners(test_case.after)
    assert await count_active_holder_edges(db=db, branch=default_branch, node_id=node_id) == _edge_count(
        test_case.after
    )
    assert holder.changelog(changelogs=changelogs, node_id=node_id) == holder.expected_changelog(
        dataset=dataset, before=test_case.start, after=test_case.after
    )
    await verify_graph(db=db)


async def _merge_owner_deleted_after_the_branch_change(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
) -> tuple[str, Branch]:
    """Add an owner on a branch, delete that owner and merge, and return the node and the branch."""
    after = _branch_change(holder)
    node_id = await holder.prepare(db=db, default_branch=default_branch, dataset=dataset, start=START)
    branch = await create_branch(db=db, branch_name="owner-deleted")
    await holder.write(db=db, branch=branch, dataset=dataset, node_id=node_id, names=after)
    # An account group is branch-agnostic, so the delete applies to the two branches.
    group = await NodeManager.get_one(db=db, branch=branch, id=dataset.ids["network-emea"], raise_on_error=True)
    await group.delete(db=db)

    assert await holder.read(db=db, branch=branch, node_id=node_id) == dataset.owners(after)
    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    owners = holder.diff_property(diff=diff, node_id=node_id)
    assert (owners.previous_value, owners.new_value, owners.conflict) == (
        holder.diff_value(dataset=dataset, names=START),
        holder.diff_value(dataset=dataset, names=after),
        None,
    )

    await merge(db=db, branch=branch)
    return node_id, branch


ATTRIBUTE_SOURCE_HOLDERS = [ATTRIBUTE_SOURCES, ATTRIBUTE_SOURCE_PROPERTY]
"""The merge copies the source edge of an attribute only when its node is active, so these lists lose a deleted source."""


@pytest.mark.parametrize(
    "holder", _params([holder for holder in ALL_HOLDERS if holder not in ATTRIBUTE_SOURCE_HOLDERS])
)
async def test_owner_added_on_a_branch_and_then_deleted_stays_in_the_owners_after_the_merge(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
) -> None:
    node_id, branch = await _merge_owner_deleted_after_the_branch_change(
        db=db, default_branch=default_branch, diff_repository=diff_repository, dataset=dataset, holder=holder
    )

    for read_branch in (default_branch, branch):
        assert await holder.read(db=db, branch=read_branch, node_id=node_id) == dataset.owners(_branch_change(holder))
    await verify_graph(db=db)


@pytest.mark.parametrize("holder", _params(ATTRIBUTE_SOURCE_HOLDERS))
async def test_source_of_an_attribute_added_on_a_branch_and_then_deleted_is_not_merged(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
) -> None:
    node_id, branch = await _merge_owner_deleted_after_the_branch_change(
        db=db, default_branch=default_branch, diff_repository=diff_repository, dataset=dataset, holder=holder
    )

    kept = tuple(name for name in _branch_change(holder) if name != "network-emea")
    assert await holder.read(db=db, branch=default_branch, node_id=node_id) == (dataset.owners(kept) or None)
    assert await holder.read(db=db, branch=branch, node_id=node_id) == dataset.owners(_branch_change(holder))
    await verify_graph(db=db)


DELETED_NODE_HOLDERS = [
    ATTRIBUTE_OWNER_PROPERTY,
    ATTRIBUTE,
    NODE,
    RELATIONSHIP_ONE,
    PROFILE,
    SOURCES,
    *FIELD_SOURCES_HOLDERS,
    PROFILE_SOURCES,
]


def _deleted_node_params() -> list[Any]:
    """Return each holder with an owner on the default branch before the branch, and with no owner before."""
    params = []
    for holder in DELETED_NODE_HOLDERS:
        changes = [(_branch_change(holder), "owner")]
        if holder is NODE:
            changes.append(((), "no_owner"))
        for after, change_name in changes:
            for start, start_name in ((START, "owner_before_the_branch"), (None, "first_owner_on_the_branch")):
                params.append(pytest.param(holder, start, after, id=f"{holder.name}-{change_name}-{start_name}"))
    return params


@pytest.mark.parametrize(("holder", "start", "after"), _deleted_node_params())
async def test_node_deleted_on_the_default_branch_conflicts_with_an_owner_change_on_a_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
    start: Names,
    after: Names,
) -> None:
    node_id = await holder.prepare(db=db, default_branch=default_branch, dataset=dataset, start=start)
    branch = await create_branch(db=db, branch_name="deleted-node")
    await holder.write(db=db, branch=branch, dataset=dataset, node_id=node_id, names=after)
    node = await NodeManager.get_one(db=db, branch=default_branch, id=node_id, raise_on_error=True)
    await node.delete(db=db)

    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    conflict = get_one_diff_node(diff_root=diff, node_uuid=node_id).conflict
    assert conflict is not None, list(diff.get_all_conflicts())
    assert (conflict.base_branch_action, conflict.diff_branch_action, conflict.resolvable) == (
        DiffAction.REMOVED,
        DiffAction.UPDATED,
        False,
    )
    assert [found.uuid for found in diff.get_all_conflicts().values()] == [conflict.uuid]
    with pytest.raises(MergeConflictsUnresolvedError):
        await merge(db=db, branch=branch)

    await merge_without_conflict_check(db=db, branch=branch)

    assert await NodeManager.get_one(db=db, branch=default_branch, id=node_id) is None
    assert (
        await count_active_holder_edges(db=db, branch=default_branch, node_id=node_id, edge_types=ALL_EDGE_TYPES) == 0
    )
    await verify_graph(db=db)


@pytest.mark.parametrize("holder", _params([ATTRIBUTE, NODE, RELATIONSHIP_ONE, SOURCES, *FIELD_SOURCES_HOLDERS]))
async def test_merge_skips_the_owner_resolution_of_a_node_deleted_after_the_diff(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
) -> None:
    node_id = await holder.prepare(db=db, default_branch=default_branch, dataset=dataset, start=START)
    branch = await create_branch(db=db, branch_name="deleted-after-diff")
    await holder.write(db=db, branch=default_branch, dataset=dataset, node_id=node_id, names=OTHER)
    await holder.write(db=db, branch=branch, dataset=dataset, node_id=node_id, names=_branch_change(holder))
    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    conflict = holder.diff_property(diff=diff, node_id=node_id).conflict
    assert conflict is not None
    await diff_repository.update_conflict_by_id(conflict_id=conflict.uuid, selection=ConflictSelection.DIFF_BRANCH)
    node = await NodeManager.get_one(db=db, branch=default_branch, id=node_id, raise_on_error=True)
    await node.delete(db=db)

    with capture_logs() as logs:
        await merge(db=db, branch=branch)

    assert await NodeManager.get_one(db=db, branch=default_branch, id=node_id) is None
    assert [(log["node_id"], log["holder"]) for log in logs if log["log_level"] == "warning"] == [
        (node_id, holder.holder)
    ]
    assert (
        await count_active_holder_edges(db=db, branch=default_branch, node_id=node_id, edge_types=ALL_EDGE_TYPES) == 0
    )
    await verify_graph(db=db)


def _has_list_change(diff: EnrichedDiffRoot, node_id: str, holder: OwnerListHolder) -> bool:
    return any(
        attribute.name == holder.field_name and diff_property.property_type is holder.property_type
        for node in diff.nodes
        if node.uuid == node_id
        for attribute in node.attributes
        for diff_property in attribute.properties
    )


@pytest.mark.parametrize("holder", _params([*SET_SOURCES_HOLDERS, ATTRIBUTE_SOURCE_PROPERTY]))
async def test_first_list_set_on_a_branch_is_merged_with_its_changelog(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
) -> None:
    after = _branch_change(holder)
    node_id = await holder.prepare(db=db, default_branch=default_branch, dataset=dataset, start=None)
    branch = await create_branch(db=db, branch_name="first-list")
    await holder.write(db=db, branch=branch, dataset=dataset, node_id=node_id, names=after)

    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    sources = holder.diff_property(diff=diff, node_id=node_id)
    assert (sources.previous_value, sources.new_value, sources.action, sources.conflict) == (
        None,
        holder.diff_value(dataset=dataset, names=after),
        DiffAction.ADDED,
        None,
    )

    changelogs = await _merge_changelogs(db=db, default_branch=default_branch, branch=branch, diff=diff)

    for read_branch in (default_branch, branch):
        assert await holder.read(db=db, branch=read_branch, node_id=node_id) == dataset.owners(after)
    assert await count_active_holder_edges(db=db, branch=default_branch, node_id=node_id) == _edge_count(after)
    assert holder.changelog(changelogs=changelogs, node_id=node_id) == holder.expected_changelog(
        dataset=dataset, before=None, after=after
    )
    await verify_graph(db=db)


@pytest.mark.parametrize(
    ("holder", "selection"),
    [
        pytest.param(holder, selection, id=f"{holder.name}-{name}")
        for holder in SET_SOURCES_HOLDERS
        for selection, name in (
            (ConflictSelection.DIFF_BRANCH, "second_branch_selected"),
            (ConflictSelection.BASE_BRANCH, "default_branch_selected"),
        )
    ],
)
async def test_second_merged_branch_with_another_list_gives_one_list(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
    selection: ConflictSelection,
) -> None:
    node_id = await holder.prepare(db=db, default_branch=default_branch, dataset=dataset, start=START)
    first_branch = await create_branch(db=db, branch_name="first-branch")
    second_branch = await create_branch(db=db, branch_name="second-branch")
    first, second = ("dc-emea", "network-emea"), ("dc-emea", "security")
    await holder.write(db=db, branch=first_branch, dataset=dataset, node_id=node_id, names=first)
    await holder.write(db=db, branch=second_branch, dataset=dataset, node_id=node_id, names=second)
    await update_diff(db=db, default_branch=default_branch, branch=first_branch, diff_repository=diff_repository)
    await merge(db=db, branch=first_branch)
    assert await holder.read(db=db, branch=default_branch, node_id=node_id) == dataset.owners(first)

    diff = await update_diff(
        db=db, default_branch=default_branch, branch=second_branch, diff_repository=diff_repository
    )
    conflict = holder.diff_property(diff=diff, node_id=node_id).conflict
    assert conflict is not None
    assert (conflict.base_branch_value, conflict.diff_branch_value) == (
        dataset.owner_list(first),
        dataset.owner_list(second),
    )
    await diff_repository.update_conflict_by_id(conflict_id=conflict.uuid, selection=selection)
    await merge(db=db, branch=second_branch)

    merged = second if selection is ConflictSelection.DIFF_BRANCH else first
    assert await holder.read(db=db, branch=default_branch, node_id=node_id) == dataset.owners(merged)
    assert await count_active_holder_edges(db=db, branch=default_branch, node_id=node_id) == len(merged)
    await verify_graph(db=db)


@pytest.mark.parametrize("holder", _params(SET_SOURCES_HOLDERS))
async def test_list_change_of_a_branch_stays_in_the_diff_after_a_rebase_and_is_merged(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
) -> None:
    after = _branch_change(holder)
    node_id = await holder.prepare(db=db, default_branch=default_branch, dataset=dataset, start=START)
    branch = await create_branch(db=db, branch_name="rebase-change")
    await holder.write(db=db, branch=branch, dataset=dataset, node_id=node_id, names=after)

    await rebase_branch_graph(db=db, branch=branch)

    assert await holder.read(db=db, branch=branch, node_id=node_id) == dataset.owners(after)
    assert await holder.read(db=db, branch=default_branch, node_id=node_id) == dataset.owners(START)
    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    sources = holder.diff_property(diff=diff, node_id=node_id)
    assert (sources.previous_value, sources.new_value, sources.action) == (
        holder.diff_value(dataset=dataset, names=START),
        holder.diff_value(dataset=dataset, names=after),
        DiffAction.UPDATED,
    )
    await merge(db=db, branch=branch)
    assert await holder.read(db=db, branch=default_branch, node_id=node_id) == dataset.owners(after)
    assert await count_active_holder_edges(db=db, branch=default_branch, node_id=node_id) == _edge_count(after)
    await verify_graph(db=db)


@pytest.mark.parametrize("holder", _params(SET_SOURCES_HOLDERS))
async def test_rebase_after_the_same_change_on_both_branches_leaves_no_list_change_to_merge(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    dataset: OwnerDataset,
    holder: OwnerListHolder,
) -> None:
    after = _branch_change(holder)
    node_id, branch, diff = await _same_change_on_both_branches(
        db=db, default_branch=default_branch, diff_repository=diff_repository, dataset=dataset, holder=holder
    )
    assert diff.get_all_conflicts() == {}

    await rebase_branch_graph(db=db, branch=branch)

    assert await holder.read(db=db, branch=branch, node_id=node_id) == dataset.owners(after)
    diff = await update_diff(db=db, default_branch=default_branch, branch=branch, diff_repository=diff_repository)
    assert not _has_list_change(diff=diff, node_id=node_id, holder=holder)
    edges_before_merge = await holder_edges(db=db, branch=default_branch, node_id=node_id)
    await merge(db=db, branch=branch)
    assert await holder_edges(db=db, branch=default_branch, node_id=node_id) == edges_before_merge
    assert await holder.read(db=db, branch=default_branch, node_id=node_id) == dataset.owners(after)
    await verify_graph(db=db)
