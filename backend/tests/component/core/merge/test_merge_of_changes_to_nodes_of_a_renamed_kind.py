"""The merge of a branch when one side renamed a kind and the other side changed a node of that kind afterwards."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.database.validation import verify_graph
from infrahub.exceptions import MergeSchemaChangesRefusedError
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.db_validation import active_value_labels
from tests.helpers.schema_load import store_default_branch_schema
from tests.node_creation import create_and_save

from .helpers import merge_with_the_components_of_a_merge

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "rename-tag"
USER_ID = "merge-user"
TAG = "TestingTag"
LABEL = "TestingLabel"
OWNER = "TestingOwner"
READ_FIELDS = ("name", "color", "owners", "parts")

NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
OWNERS: dict[str, Any] = {
    "name": "owners",
    "peer": OWNER,
    "cardinality": "many",
    "optional": True,
    "identifier": "tag__owner",
}
PARTS: dict[str, Any] = {
    "name": "parts",
    "peer": OWNER,
    "cardinality": "many",
    "optional": True,
    "identifier": "tag__part",
}


@dataclass(frozen=True)
class TagData:
    """The tag, created before the branch with `owner-one` as its owner, and two owners that no tag has yet."""

    tag_id: str
    owner_one_id: str
    owner_two_id: str
    part_id: str


def _tag_file(attributes: list[dict[str, Any]], relationships: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "version": "1.0",
        "nodes": [
            {"name": "Owner", "namespace": "Testing", "include_in_menu": False, "attributes": [NAME]},
            {
                "name": "Tag",
                "namespace": "Testing",
                "include_in_menu": False,
                "attributes": attributes,
                "relationships": relationships,
            },
        ],
    }


async def _rename_tag_to_label(db: InfrahubDatabase, branch: Branch) -> None:
    """Load the tag kind on `branch` under the name `TestingLabel`, by its ID, with its fields as they are."""
    tag = registry.schema.get_schema_branch(name=branch.name).get(name=TAG, duplicate=False)
    schema_file = {
        "version": "1.0",
        "nodes": [
            {
                "id": tag.get_id(),
                "name": "Label",
                "namespace": "Testing",
                "include_in_menu": False,
                "attributes": [
                    {"id": a.get_id(), "name": a.name, "kind": a.kind, "optional": a.optional, "unique": a.unique}
                    for a in tag.attributes
                    if not a.inherited
                ],
                "relationships": [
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
            }
        ],
    }
    await load_schema_file(db=db, branch=branch, schema_file=schema_file)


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


async def _add_color(db: InfrahubDatabase, branch: Branch, data: TagData) -> None:
    await load_schema_file(db=db, branch=branch, schema_file=_tag_file([NAME, COLOR], [OWNERS]))
    tag = await NodeManager.get_one(db=db, branch=branch, id=data.tag_id, raise_on_error=True)
    tag.color.value = "red"
    await tag.save(db=db)


async def _add_owner_two(db: InfrahubDatabase, branch: Branch, data: TagData) -> None:
    tag = await NodeManager.get_one(db=db, branch=branch, id=data.tag_id, raise_on_error=True)
    await tag.owners.update(db=db, data=[data.owner_one_id, data.owner_two_id])
    await tag.save(db=db)


async def _add_parts(db: InfrahubDatabase, branch: Branch, data: TagData) -> None:
    await load_schema_file(db=db, branch=branch, schema_file=_tag_file([NAME], [OWNERS, PARTS]))
    tag = await NodeManager.get_one(db=db, branch=branch, id=data.tag_id, raise_on_error=True)
    await tag.parts.update(db=db, data=[data.part_id])
    await tag.save(db=db)


async def _remove_color(db: InfrahubDatabase, branch: Branch, data: TagData) -> None:
    await load_schema_file(db=db, branch=branch, schema_file=_tag_file([NAME, {**COLOR, "state": "absent"}], [OWNERS]))


async def _delete_tag(db: InfrahubDatabase, branch: Branch, data: TagData) -> None:
    tag = await NodeManager.get_one(db=db, branch=branch, id=data.tag_id, raise_on_error=True)
    await tag.delete(db=db)


async def _rename_the_value(db: InfrahubDatabase, branch: Branch, data: TagData) -> None:
    tag = await NodeManager.get_one(db=db, branch=branch, id=data.tag_id, raise_on_error=True)
    tag.name.value = "tag-renamed"
    await tag.save(db=db)


type Change = Callable[[InfrahubDatabase, Branch, TagData], Awaitable[None]]

BRANCH_RENAMED_TEXT = (
    "The branch renamed the kind 'TestingTag' to 'TestingLabel', and the default branch deleted, added an attribute "
    "to or changed the peers of 1 node of that kind ({tag_id}). Make the branch's changes "
    "again on a new branch without the rename."
)
DEFAULT_BRANCH_RENAMED_TEXT = (
    "The default branch renamed the kind 'TestingTag' to 'TestingLabel', and the branch added an attribute to 1 node "
    "of that kind ({tag_id}). Make the branch's changes again on a new branch created after the rename."
)


@dataclass(frozen=True)
class RefusedCase:
    name: str
    default_branch_renames: bool
    """Whether the default branch renames the kind and the branch changes the tag, or the reverse."""

    change: Change
    expected_text: str


@dataclass(frozen=True)
class MergedCase:
    name: str
    default_branch_renames: bool
    change: Change
    expected_tag: Callable[[TagData], dict[str, Any]]


REFUSED_CASES = [
    RefusedCase(
        name="default_branch_adds_an_attribute_and_sets_it",
        default_branch_renames=False,
        change=_add_color,
        expected_text=BRANCH_RENAMED_TEXT,
    ),
    RefusedCase(
        name="default_branch_adds_a_peer_through_a_relationship_from_before_the_branch",
        default_branch_renames=False,
        change=_add_owner_two,
        expected_text=BRANCH_RENAMED_TEXT,
    ),
    RefusedCase(
        name="default_branch_adds_a_relationship_and_sets_a_peer",
        default_branch_renames=False,
        change=_add_parts,
        expected_text=BRANCH_RENAMED_TEXT,
    ),
    RefusedCase(
        name="default_branch_deletes_the_node",
        default_branch_renames=False,
        change=_delete_tag,
        expected_text=BRANCH_RENAMED_TEXT,
    ),
    RefusedCase(
        name="branch_adds_an_attribute_and_sets_it",
        default_branch_renames=True,
        change=_add_color,
        expected_text=DEFAULT_BRANCH_RENAMED_TEXT,
    ),
]

MERGED_CASES = [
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
    part = await create_and_save(db=db, branch=default_branch, schema=OWNER, name="part-one")
    color = {} if tag_color is None else {"color": tag_color}
    tag = await create_and_save(db=db, branch=default_branch, schema=TAG, name="tag-one", owners=[owner_one], **color)
    data = TagData(tag_id=tag.id, owner_one_id=owner_one.id, owner_two_id=owner_two.id, part_id=part.id)
    branch = await create_branch(branch_name=BRANCH_NAME, db=db)
    renaming, changing = (default_branch, branch) if default_branch_renames else (branch, default_branch)
    await _rename_tag_to_label(db=db, branch=renaming)
    await change(db, changing, data)
    return branch, data


@pytest.mark.parametrize("case", REFUSED_CASES, ids=lambda case: case.name)
async def test_merge_is_refused_before_any_write(
    case: RefusedCase,
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    branch, data = await _prepare(
        db=db, default_branch=default_branch, default_branch_renames=case.default_branch_renames, change=case.change
    )
    tag_before = await _read_tag(db=db, branch=default_branch, tag_id=data.tag_id)
    expected_text = case.expected_text.format(tag_id=data.tag_id)

    with pytest.raises(MergeSchemaChangesRefusedError, match=f"^{re.escape(expected_text)}$"):
        await merge_with_the_components_of_a_merge(
            db=db,
            branch=branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

    assert await _read_tag(db=db, branch=default_branch, tag_id=data.tag_id) == tag_before
    application = await build_merge_application_repository(db=db).get_latest_merge_application(
        source_branch=branch.name
    )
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
        db=db, branch=branch, default_branch=default_branch, dependency_provider=dependency_provider, user_id=USER_ID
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

    await merge_with_the_components_of_a_merge(
        db=db, branch=branch, default_branch=default_branch, dependency_provider=dependency_provider, user_id=USER_ID
    )

    registry.schema.set_schema_branch(
        name=default_branch.name, schema=await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    )
    assert await _read_tag(db=db, branch=default_branch, tag_id=data.tag_id) == {
        "kind": LABEL,
        "name": "tag-one",
        "owners": [data.owner_one_id],
    }
    assert (
        await active_value_labels(db=db, node_id=data.tag_id, attribute_name="color", branch_name=default_branch.name)
        == []
    )
    await verify_graph(db=db, kinds=[TAG, LABEL, OWNER, *INTERNAL_SCHEMA_NODE_KINDS])
