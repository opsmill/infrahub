"""The nodes that a branch created are read from the actions that the stored diff of the branch holds."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import DiffAction
from infrahub.core.diff.model.path import BranchTrackingId, EnrichedDiffs, NameTrackingId, NodeIdentifier
from infrahub.core.diff.parent_node_adder import DiffParentNodeAdder
from infrahub.core.diff.query.created_node_uuids import DiffCreatedNodeUuidsQuery
from infrahub.core.diff.repository.deserializer import EnrichedDiffDeserializer
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.timestamp import Timestamp
from tests.helpers.diff_factories import EnrichedNodeFactory, EnrichedRootFactory
from tests.helpers.kept_core_schema import KEPT_CORE_SCHEMA
from tests.helpers.planner_statistics import refresh_planner_statistics
from tests.helpers.query_plan import explain_plan_operators

from .base import DiffRepositoryTestBase

if TYPE_CHECKING:
    from infrahub.core.diff.model.path import EnrichedDiffNode, EnrichedDiffRoot, TrackingId
    from infrahub.database import InfrahubDatabase

pytestmark = pytest.mark.usefixtures("graph_without_kept_core_schema")

BASE_BRANCH_NAME = "main"
BRANCH_NAME = "created-nodes"
OTHER_BRANCH_NAME = "other-branch"
DEVICE_KIND = "TestingDevice"
RENAMED_DEVICE_KIND = "TestingAppliance"
DIFF_FROM = Timestamp("2024-06-15T18:35:20Z")
DIFF_TO = Timestamp("2024-06-15T18:49:40Z")

CREATED_ATLANTA_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
CREATED_BOSTON_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
UPDATED_ID = "18a2cd60-3333-4a6b-9c3d-2e4f6a8b0c1d"
REMOVED_ID = "18a2cd60-4444-4a6b-9c3d-2e4f6a8b0c1d"
UNCHANGED_ID = "18a2cd60-5555-4a6b-9c3d-2e4f6a8b0c1d"
KIND_CHANGED_ID = "18a2cd60-6666-4a6b-9c3d-2e4f6a8b0c1d"
CREATED_ON_DEFAULT_BRANCH_ID = "18a2cd60-7777-4a6b-9c3d-2e4f6a8b0c1d"
CREATED_ON_OTHER_BRANCH_ID = "18a2cd60-8888-4a6b-9c3d-2e4f6a8b0c1d"
CREATED_IN_NAMED_DIFF_ID = "18a2cd60-9999-4a6b-9c3d-2e4f6a8b0c1d"
CREATED_BEFORE_LAST_MERGE_ID = "18a2cd60-aaaa-4a6b-9c3d-2e4f6a8b0c1d"
CANDIDATE_IDS = [
    CREATED_ATLANTA_ID,
    CREATED_BOSTON_ID,
    UPDATED_ID,
    REMOVED_ID,
    UNCHANGED_ID,
    KIND_CHANGED_ID,
    CREATED_ON_DEFAULT_BRANCH_ID,
    CREATED_ON_OTHER_BRANCH_ID,
    CREATED_IN_NAMED_DIFF_ID,
    CREATED_BEFORE_LAST_MERGE_ID,
]

WHOLE_GRAPH_SCANS = ("AllNodesScan", "NodeByLabelScan", "UnionNodeByLabelsScan", "NodeIndexScan")


@dataclass(frozen=True)
class DiffNodeSpec:
    uuid: str
    action: DiffAction
    kind: str = DEVICE_KIND


def _diff_node(spec: DiffNodeSpec, position: int) -> EnrichedDiffNode:
    return EnrichedNodeFactory.build(
        identifier=NodeIdentifier(uuid=spec.uuid, kind=spec.kind, db_id=f"vertex-{position}"),
        action=spec.action,
        attributes=set(),
        relationships=set(),
    )


def _diff_root(
    diff_branch_name: str, tracking_id: TrackingId, nodes: list[DiffNodeSpec], partner_uuid: str | None = None
) -> EnrichedDiffRoot:
    root = EnrichedRootFactory.build(
        base_branch_name=BASE_BRANCH_NAME,
        diff_branch_name=diff_branch_name,
        from_time=DIFF_FROM,
        to_time=DIFF_TO,
        nodes={_diff_node(spec=spec, position=position) for position, spec in enumerate(nodes)},
        tracking_id=tracking_id,
    )
    if partner_uuid is not None:
        root.partner_uuid = partner_uuid
    return root


async def _save_diff(
    diff_repository: DiffRepository,
    diff_branch_name: str,
    tracking_id: TrackingId,
    nodes: list[DiffNodeSpec],
    default_branch_nodes: list[DiffNodeSpec],
) -> None:
    """Store the diff of the branch with its partner, the diff of the default branch under the same tracking ID."""
    branch_root = _diff_root(diff_branch_name=diff_branch_name, tracking_id=tracking_id, nodes=nodes)
    default_branch_root = _diff_root(
        diff_branch_name=BASE_BRANCH_NAME,
        tracking_id=tracking_id,
        nodes=default_branch_nodes,
        partner_uuid=branch_root.uuid,
    )
    branch_root.partner_uuid = default_branch_root.uuid
    await diff_repository.save(
        enriched_diffs=EnrichedDiffs(
            base_branch_name=BASE_BRANCH_NAME,
            diff_branch_name=diff_branch_name,
            diff_branch_diff=branch_root,
            base_branch_diff=default_branch_root,
        ),
        do_summary_counts=False,
    )


class TestDiffCreatedNodeUuids(DiffRepositoryTestBase):
    @pytest.fixture(scope="class")
    def diff_repository(self, db: InfrahubDatabase) -> DiffRepository:
        return DiffRepository(
            db=db, deserializer=EnrichedDiffDeserializer(DiffParentNodeAdder()), max_save_batch_size=30
        )

    @pytest.fixture(scope="class")
    async def stored_diffs(self, db: InfrahubDatabase, diff_repository: DiffRepository) -> None:
        await KEPT_CORE_SCHEMA.empty_database(db=db)
        branch_tracking_id = BranchTrackingId(name=BRANCH_NAME)
        await _save_diff(
            diff_repository=diff_repository,
            diff_branch_name=BRANCH_NAME,
            tracking_id=branch_tracking_id,
            nodes=[DiffNodeSpec(uuid=CREATED_BEFORE_LAST_MERGE_ID, action=DiffAction.ADDED)],
            default_branch_nodes=[],
        )
        await diff_repository.mark_tracking_ids_merged(tracking_ids=[branch_tracking_id])
        await _save_diff(
            diff_repository=diff_repository,
            diff_branch_name=BRANCH_NAME,
            tracking_id=branch_tracking_id,
            nodes=[
                DiffNodeSpec(uuid=CREATED_BOSTON_ID, action=DiffAction.ADDED),
                DiffNodeSpec(uuid=CREATED_ATLANTA_ID, action=DiffAction.ADDED),
                DiffNodeSpec(uuid=UPDATED_ID, action=DiffAction.UPDATED),
                DiffNodeSpec(uuid=REMOVED_ID, action=DiffAction.REMOVED),
                DiffNodeSpec(uuid=UNCHANGED_ID, action=DiffAction.UNCHANGED),
                DiffNodeSpec(uuid=KIND_CHANGED_ID, action=DiffAction.REMOVED),
                DiffNodeSpec(uuid=KIND_CHANGED_ID, action=DiffAction.ADDED, kind=RENAMED_DEVICE_KIND),
            ],
            default_branch_nodes=[DiffNodeSpec(uuid=CREATED_ON_DEFAULT_BRANCH_ID, action=DiffAction.ADDED)],
        )
        await _save_diff(
            diff_repository=diff_repository,
            diff_branch_name=BRANCH_NAME,
            tracking_id=NameTrackingId(name="named-diff"),
            nodes=[DiffNodeSpec(uuid=CREATED_IN_NAMED_DIFF_ID, action=DiffAction.ADDED)],
            default_branch_nodes=[],
        )
        await _save_diff(
            diff_repository=diff_repository,
            diff_branch_name=OTHER_BRANCH_NAME,
            tracking_id=BranchTrackingId(name=OTHER_BRANCH_NAME),
            nodes=[DiffNodeSpec(uuid=CREATED_ON_OTHER_BRANCH_ID, action=DiffAction.ADDED)],
            default_branch_nodes=[],
        )

    async def test_created_nodes_are_the_nodes_that_the_diff_of_the_branch_holds_with_the_action_added_only(
        self, diff_repository: DiffRepository, stored_diffs: None
    ) -> None:
        uuids = await diff_repository.get_created_node_uuids(
            diff_branch_name=BRANCH_NAME,
            tracking_id=BranchTrackingId(name=BRANCH_NAME),
            node_ids=CANDIDATE_IDS,
        )

        assert sorted(uuids) == [CREATED_ATLANTA_ID, CREATED_BOSTON_ID]

    async def test_created_nodes_are_limited_to_the_candidates(
        self, diff_repository: DiffRepository, stored_diffs: None
    ) -> None:
        uuids = await diff_repository.get_created_node_uuids(
            diff_branch_name=BRANCH_NAME,
            tracking_id=BranchTrackingId(name=BRANCH_NAME),
            node_ids=[CREATED_BOSTON_ID, UPDATED_ID],
        )

        assert uuids == [CREATED_BOSTON_ID]

    async def test_branch_without_a_stored_diff_has_no_created_node(
        self, diff_repository: DiffRepository, stored_diffs: None
    ) -> None:
        uuids = await diff_repository.get_created_node_uuids(
            diff_branch_name="never-compared",
            tracking_id=BranchTrackingId(name="never-compared"),
            node_ids=CANDIDATE_IDS,
        )

        assert uuids == []

    async def test_read_of_the_created_nodes_starts_from_the_diff_of_the_branch(
        self, db: InfrahubDatabase, stored_diffs: None
    ) -> None:
        await refresh_planner_statistics(db=db)
        query = DiffCreatedNodeUuidsQuery(
            diff_branch_name=BRANCH_NAME,
            tracking_id=BranchTrackingId(name=BRANCH_NAME).serialize(),
            node_ids=CANDIDATE_IDS,
        )

        plan_operators = await explain_plan_operators(db=db, query=query)

        root_seeks = [
            operator for operator in plan_operators if "NodeIndexSeek" in operator and "diff_root:DiffRoot" in operator
        ]
        assert len(root_seeks) == 1, plan_operators
        scans = [
            operator
            for operator in plan_operators
            if any(scan in operator.partition(": ")[0] for scan in WHOLE_GRAPH_SCANS)
        ]
        assert scans == []
