from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import PermissionDecision
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.failing_node_filter import (
    FailingNodeKey,
    FailingNodeOfViewer,
    FailingNodeScope,
    FailingNodesOfViewer,
    FailingNodeViewFilter,
    StoredLabelsReader,
)
from infrahub.core.schema_change.history_reader import StoredFailingNodes
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from infrahub.permissions.manager import PermissionManager
from tests.component.core.schema_change.failing_node_helpers import create_named_node, create_viewer
from tests.helpers.schema import load_schema
from tests.helpers.schema.tag import TAG

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.query.node import NodeStoredLabels
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

TAG_KIND = "TestingTag"
VIEWER_BRANCH = "branch-of-the-viewer"
MERGED_BRANCH = "branch-that-was-merged"
DELETED_TAG_DETAIL = "tag-deleted does not match the regular expression"
VALIDATION_ID = "18ef76a0-5555-4a6b-9c3d-2e4f6a8b0c1d"
MERGE_VALIDATION_ID = "18ef76a0-6666-4a6b-9c3d-2e4f6a8b0c1d"
VIEWER_OF_TAGS = "viewer-of-tags"
VIEWER_OF_OTHER_BRANCHES = "viewer-of-other-branches"
VIEWER_OF_TAGS_ON_THE_DEFAULT_BRANCH = "viewer-of-tags-on-the-default-branch"


class RecordingStoredLabelsReader:
    """Reads the stored labels of the database, and records the branch and the IDs of each read."""

    def __init__(self, reader: StoredLabelsReader) -> None:
        self.reader = reader
        self.reads: list[tuple[str, frozenset[str]]] = []

    async def get_stored_labels(
        self, db: InfrahubDatabase, ids: list[str], branch: str, label_names: list[str]
    ) -> dict[str, NodeStoredLabels]:
        self.reads.append((branch, frozenset(ids)))
        return await self.reader.get_stored_labels(db=db, ids=ids, branch=branch, label_names=label_names)


@dataclass(frozen=True)
class SeededTags:
    """Tags of the default branch, of a branch of the viewer and of a branch that was merged.

    The default branch holds a tag from before the viewer branch was created, which every branch holds, and a tag
    created after it. A tag of the default branch was deleted.
    """

    default_branch: Branch
    viewer_branch: Branch
    merged_branch: Branch
    sessions: dict[str, AccountSession]
    tag_of_every_branch_id: str
    tag_of_the_viewer_branch_id: str
    tag_created_after_the_viewer_branch_id: str
    """A tag of the default branch that the viewer branch does not hold."""

    tag_of_the_merged_branch_id: str
    deleted_tag_id: str


class TestFailingNodeViewFilter:
    @pytest.fixture(scope="class")
    async def seeded_tags(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        default_permission_backend_scope_class: None,
    ) -> SeededTags:
        default_branch = default_branch_scope_class
        await load_schema(db=db, schema=SchemaRoot(nodes=[TAG]))
        sessions = {
            VIEWER_OF_TAGS: await create_viewer(
                db=db, name=VIEWER_OF_TAGS, viewable=[("Testing", "Tag", PermissionDecision.ALLOW_ALL)]
            ),
            VIEWER_OF_OTHER_BRANCHES: await create_viewer(
                db=db, name=VIEWER_OF_OTHER_BRANCHES, viewable=[("*", "*", PermissionDecision.ALLOW_OTHER)]
            ),
            VIEWER_OF_TAGS_ON_THE_DEFAULT_BRANCH: await create_viewer(
                db=db,
                name=VIEWER_OF_TAGS_ON_THE_DEFAULT_BRANCH,
                viewable=[("Testing", "Tag", PermissionDecision.ALLOW_DEFAULT)],
            ),
        }
        tag_of_every_branch = await create_named_node(
            db=db, branch=default_branch, kind=TAG_KIND, name="tag-of-every-branch"
        )
        deleted_tag = await create_named_node(db=db, branch=default_branch, kind=TAG_KIND, name="tag-deleted")
        await deleted_tag.delete(db=db)
        viewer_branch = await create_branch(branch_name=VIEWER_BRANCH, db=db)
        tag_of_the_viewer_branch = await create_named_node(
            db=db, branch=viewer_branch, kind=TAG_KIND, name="tag-of-the-viewer-branch"
        )
        tag_created_after_the_viewer_branch = await create_named_node(
            db=db, branch=default_branch, kind=TAG_KIND, name="tag-created-after-the-viewer-branch"
        )
        merged_branch = await create_branch(branch_name=MERGED_BRANCH, db=db)
        tag_of_the_merged_branch = await create_named_node(
            db=db, branch=merged_branch, kind=TAG_KIND, name="tag-of-the-merged-branch"
        )
        return SeededTags(
            default_branch=default_branch,
            viewer_branch=viewer_branch,
            merged_branch=merged_branch,
            sessions=sessions,
            tag_of_every_branch_id=tag_of_every_branch.id,
            tag_of_the_viewer_branch_id=tag_of_the_viewer_branch.id,
            tag_created_after_the_viewer_branch_id=tag_created_after_the_viewer_branch.id,
            tag_of_the_merged_branch_id=tag_of_the_merged_branch.id,
            deleted_tag_id=deleted_tag.id,
        )

    async def _view_filter(
        self, db: InfrahubDatabase, seeded: SeededTags, viewer: str, node_manager: StoredLabelsReader
    ) -> FailingNodeViewFilter:
        permission_manager = await PermissionManager.load_for_account(
            db=db,
            branch=seeded.default_branch,
            default_branch_name=seeded.default_branch.name,
            account_session=seeded.sessions[viewer],
            change_check=ChangeCheckCommunity(),
        )
        return FailingNodeViewFilter(db=db, node_manager=node_manager, permission_manager=permission_manager)

    async def _filter_nodes_read_on_the_viewer_branch(
        self, db: InfrahubDatabase, seeded: SeededTags, viewer: str, permission_branches: tuple[str, ...]
    ) -> FailingNodesOfViewer:
        view_filter = await self._view_filter(db=db, seeded=seeded, viewer=viewer, node_manager=NodeManager)
        key = FailingNodeKey(
            validation_id=VALIDATION_ID,
            scope=FailingNodeScope(branch=seeded.viewer_branch.name, permission_branches=permission_branches),
        )
        of_viewer = await view_filter.filter(
            stored={
                key: StoredFailingNodes(
                    total=3,
                    node_ids=(
                        seeded.tag_of_the_viewer_branch_id,
                        seeded.tag_created_after_the_viewer_branch_id,
                        seeded.deleted_tag_id,
                    ),
                    details=("", "", DELETED_TAG_DETAIL),
                )
            }
        )
        return of_viewer[key]

    def _tag(self, node_id: str, display_label: str) -> FailingNodeOfViewer:
        return FailingNodeOfViewer(id=node_id, kind=TAG_KIND, display_label=display_label, detail=None)

    async def test_node_that_the_branch_of_a_validation_does_not_hold_is_read_on_the_other_branches_of_the_permission(
        self, db: InfrahubDatabase, seeded_tags: SeededTags
    ) -> None:
        seeded = seeded_tags

        of_viewer = await self._filter_nodes_read_on_the_viewer_branch(
            db=db,
            seeded=seeded,
            viewer=VIEWER_OF_TAGS,
            permission_branches=(seeded.default_branch.name, seeded.viewer_branch.name),
        )
        of_viewer_on_the_viewer_branch_only = await self._filter_nodes_read_on_the_viewer_branch(
            db=db, seeded=seeded, viewer=VIEWER_OF_TAGS, permission_branches=(seeded.viewer_branch.name,)
        )

        tag_of_the_viewer_branch = self._tag(
            node_id=seeded.tag_of_the_viewer_branch_id, display_label="tag-of-the-viewer-branch"
        )
        assert of_viewer == FailingNodesOfViewer(
            total=3,
            nodes=(
                tag_of_the_viewer_branch,
                self._tag(
                    node_id=seeded.tag_created_after_the_viewer_branch_id,
                    display_label="tag-created-after-the-viewer-branch",
                ),
            ),
            hidden_count=1,
        )
        assert of_viewer_on_the_viewer_branch_only == FailingNodesOfViewer(
            total=3, nodes=(tag_of_the_viewer_branch,), hidden_count=2
        )

    async def test_viewer_needs_the_view_permission_on_every_branch_of_the_permission_to_read_a_node(
        self, db: InfrahubDatabase, seeded_tags: SeededTags
    ) -> None:
        seeded = seeded_tags

        on_both_branches = await self._filter_nodes_read_on_the_viewer_branch(
            db=db,
            seeded=seeded,
            viewer=VIEWER_OF_OTHER_BRANCHES,
            permission_branches=(seeded.default_branch.name, seeded.viewer_branch.name),
        )
        on_the_viewer_branch_only = await self._filter_nodes_read_on_the_viewer_branch(
            db=db, seeded=seeded, viewer=VIEWER_OF_OTHER_BRANCHES, permission_branches=(seeded.viewer_branch.name,)
        )
        of_viewer_on_the_default_branch_only = await self._filter_nodes_read_on_the_viewer_branch(
            db=db,
            seeded=seeded,
            viewer=VIEWER_OF_TAGS_ON_THE_DEFAULT_BRANCH,
            permission_branches=(seeded.default_branch.name, seeded.viewer_branch.name),
        )

        assert on_both_branches == FailingNodesOfViewer(total=3, nodes=(), hidden_count=3)
        assert of_viewer_on_the_default_branch_only == FailingNodesOfViewer(total=3, nodes=(), hidden_count=3)
        assert on_the_viewer_branch_only == FailingNodesOfViewer(
            total=3,
            nodes=(self._tag(node_id=seeded.tag_of_the_viewer_branch_id, display_label="tag-of-the-viewer-branch"),),
            hidden_count=2,
        )

    async def test_scopes_of_one_call_read_each_branch_once_and_a_merged_branch_for_the_nodes_the_default_branch_does_not_hold(
        self, db: InfrahubDatabase, seeded_tags: SeededTags
    ) -> None:
        seeded = seeded_tags
        default_branch, viewer_branch, merged_branch = (
            seeded.default_branch.name,
            seeded.viewer_branch.name,
            seeded.merged_branch.name,
        )
        reader = RecordingStoredLabelsReader(reader=NodeManager)
        view_filter = await self._view_filter(db=db, seeded=seeded, viewer=VIEWER_OF_TAGS, node_manager=reader)
        of_the_merge = FailingNodeKey(
            validation_id=MERGE_VALIDATION_ID,
            scope=FailingNodeScope(
                branch=default_branch, permission_branches=(default_branch,), fallback_branches=(merged_branch,)
            ),
        )
        of_the_viewer_branch = FailingNodeKey(
            validation_id=VALIDATION_ID,
            scope=FailingNodeScope(branch=viewer_branch, permission_branches=(default_branch, viewer_branch)),
        )

        of_viewer = await view_filter.filter(
            stored={
                of_the_merge: StoredFailingNodes(
                    total=3,
                    node_ids=(seeded.tag_of_every_branch_id, seeded.tag_of_the_merged_branch_id, seeded.deleted_tag_id),
                    details=("", "", DELETED_TAG_DETAIL),
                ),
                of_the_viewer_branch: StoredFailingNodes(
                    total=3,
                    node_ids=(
                        seeded.tag_of_the_viewer_branch_id,
                        seeded.tag_created_after_the_viewer_branch_id,
                        seeded.deleted_tag_id,
                    ),
                    details=("", "", DELETED_TAG_DETAIL),
                ),
            }
        )

        assert of_viewer == {
            of_the_merge: FailingNodesOfViewer(
                total=3,
                nodes=(
                    self._tag(node_id=seeded.tag_of_every_branch_id, display_label="tag-of-every-branch"),
                    self._tag(node_id=seeded.tag_of_the_merged_branch_id, display_label="tag-of-the-merged-branch"),
                ),
                hidden_count=1,
            ),
            of_the_viewer_branch: FailingNodesOfViewer(
                total=3,
                nodes=(
                    self._tag(node_id=seeded.tag_of_the_viewer_branch_id, display_label="tag-of-the-viewer-branch"),
                    self._tag(
                        node_id=seeded.tag_created_after_the_viewer_branch_id,
                        display_label="tag-created-after-the-viewer-branch",
                    ),
                ),
                hidden_count=1,
            ),
        }
        assert reader.reads == [
            (
                viewer_branch,
                frozenset(
                    [
                        seeded.tag_of_the_viewer_branch_id,
                        seeded.tag_created_after_the_viewer_branch_id,
                        seeded.deleted_tag_id,
                    ]
                ),
            ),
            (
                default_branch,
                frozenset(
                    [
                        seeded.tag_of_every_branch_id,
                        seeded.tag_of_the_merged_branch_id,
                        seeded.deleted_tag_id,
                        seeded.tag_created_after_the_viewer_branch_id,
                    ]
                ),
            ),
            (merged_branch, frozenset([seeded.tag_of_the_merged_branch_id, seeded.deleted_tag_id])),
        ]

    async def test_scopes_that_order_the_same_branches_differently_read_each_branch_once(
        self, db: InfrahubDatabase, seeded_tags: SeededTags
    ) -> None:
        seeded = seeded_tags
        default_branch, viewer_branch = seeded.default_branch.name, seeded.viewer_branch.name
        reader = RecordingStoredLabelsReader(reader=NodeManager)
        view_filter = await self._view_filter(db=db, seeded=seeded, viewer=VIEWER_OF_TAGS, node_manager=reader)
        of_the_merge_of_the_branch = FailingNodeKey(
            validation_id=MERGE_VALIDATION_ID,
            scope=FailingNodeScope(
                branch=default_branch, permission_branches=(default_branch,), fallback_branches=(viewer_branch,)
            ),
        )
        of_the_branch = FailingNodeKey(
            validation_id=VALIDATION_ID,
            scope=FailingNodeScope(branch=viewer_branch, permission_branches=(default_branch, viewer_branch)),
        )

        of_viewer = await view_filter.filter(
            stored={
                of_the_merge_of_the_branch: StoredFailingNodes(
                    total=3,
                    node_ids=(seeded.tag_of_every_branch_id, seeded.tag_of_the_viewer_branch_id, seeded.deleted_tag_id),
                    details=("", "", DELETED_TAG_DETAIL),
                ),
                of_the_branch: StoredFailingNodes(
                    total=2,
                    node_ids=(seeded.tag_of_the_viewer_branch_id, seeded.tag_created_after_the_viewer_branch_id),
                    details=("", ""),
                ),
            }
        )

        tag_of_the_viewer_branch = self._tag(
            node_id=seeded.tag_of_the_viewer_branch_id, display_label="tag-of-the-viewer-branch"
        )
        assert of_viewer == {
            of_the_merge_of_the_branch: FailingNodesOfViewer(
                total=3,
                nodes=(
                    self._tag(node_id=seeded.tag_of_every_branch_id, display_label="tag-of-every-branch"),
                    tag_of_the_viewer_branch,
                ),
                hidden_count=1,
            ),
            of_the_branch: FailingNodesOfViewer(
                total=2,
                nodes=(
                    tag_of_the_viewer_branch,
                    self._tag(
                        node_id=seeded.tag_created_after_the_viewer_branch_id,
                        display_label="tag-created-after-the-viewer-branch",
                    ),
                ),
                hidden_count=0,
            ),
        }
        assert reader.reads == [
            (
                default_branch,
                frozenset(
                    [
                        seeded.tag_of_every_branch_id,
                        seeded.tag_of_the_viewer_branch_id,
                        seeded.deleted_tag_id,
                        seeded.tag_created_after_the_viewer_branch_id,
                    ]
                ),
            ),
            (
                viewer_branch,
                frozenset(
                    [
                        seeded.tag_of_the_viewer_branch_id,
                        seeded.deleted_tag_id,
                        seeded.tag_created_after_the_viewer_branch_id,
                    ]
                ),
            ),
        ]
