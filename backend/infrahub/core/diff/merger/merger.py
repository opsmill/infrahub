from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.constants import SYSTEM_USER_ID, DiffAction
from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.core.diff.query.bulk_merge import (
    BulkMergeAttributePropertyEdgesQuery,
    BulkMergeCardinalityOneResolutionQuery,
    BulkMergeNodeExistenceQuery,
    BulkMergeOwnershipEdgesQuery,
    BulkMergeRelationshipEdgesQuery,
    BulkMergeRelationshipPropertyEdgesQuery,
)
from infrahub.core.diff.query.filters import EnrichedDiffQueryFilters
from infrahub.core.diff.query.merge import DiffMergeMetadataQuery
from infrahub.core.ownership.models import StoredOwnerState
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.query.node_agnostic_retirement import RetireNodeAgnosticFieldsQuery
from infrahub.core.query.rollback import RollbackScope
from infrahub.database import retry_db_transaction
from infrahub.log import get_logger

from .exclusion_plan import MergeExclusionPlan

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.diff.repository.repository import DiffRepository
    from infrahub.core.rollback import GraphRollbacker
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase

    from .exclusion_plan import MergeExclusionPlanBuilder

log = get_logger()


class DiffMerger:
    """Merges a source branch into a target branch (default branch only).

    1. Loads the enriched diff and builds a path-level merge exclusion plan from conflicts.
    2. Runs bulk Cypher merge queries that read source-branch edges, applying the exclusion
       plan so that BASE-resolved conflicts are skipped and DIFF-resolved cardinality-one
       rel conflicts get explicit cleanup of base-only peers.
    3. Updates metadata and supports rollback.
    """

    metadata_batch_size = 500

    def __init__(
        self,
        db: InfrahubDatabase,
        source_branch: Branch,
        destination_branch: Branch,
        diff_repository: DiffRepository,
        exclusion_plan_builder: MergeExclusionPlanBuilder,
        rollbacker: GraphRollbacker,
    ) -> None:
        self.source_branch = source_branch
        self.destination_branch = destination_branch
        self.db = db
        self.diff_repository = diff_repository
        self.exclusion_plan_builder = exclusion_plan_builder
        self.rollbacker = rollbacker
        self._merge_started = False

    @property
    def merge_started(self) -> bool:
        """Whether this instance began writing the merge on the destination."""
        return self._merge_started

    async def merge_graph(
        self, at: Timestamp, user_id: str = SYSTEM_USER_ID, excluded_kinds: Sequence[str] = ()
    ) -> None:
        """Write the changes of the source branch's diff on the destination branch.

        Args:
            excluded_kinds: Kinds whose nodes the merge leaves out. It writes no metadata and no edge of a node, of
                an attribute or of a relationship for a node of these kinds, and no new property edge of a
                relationship that has a node of these kinds on one end. It can still close a property edge of
                such a relationship that the destination holds, when the node on the other end has another kind.

        """
        tracking_id = BranchTrackingId(name=self.source_branch.name)

        log.info("Querying conflicted node UUIDs")
        conflict_uuids = await self.diff_repository.get_conflicted_node_uuids(
            diff_branch_name=self.source_branch.name,
            tracking_id=tracking_id,
        )
        if conflict_uuids:
            log.info(f"Loading enriched diff for {len(conflict_uuids)} conflicted node(s)")
            enriched_diff = await self.diff_repository.get_one(
                diff_branch_name=self.source_branch.name,
                tracking_id=tracking_id,
                filters=EnrichedDiffQueryFilters(ids=list(conflict_uuids)),
            )
            plan = self.exclusion_plan_builder.build(
                diff=enriched_diff,
                schema_branch=self.db.schema.get_schema_branch(name=self.source_branch.name),
                excluded_kinds=excluded_kinds,
            )
        else:
            plan = MergeExclusionPlan()
        log.info(
            "Merge exclusion plan built",
            excluded_nodes=len(plan.excluded_node_uuids),
            excluded_attr_props=len(plan.excluded_attribute_property_paths),
            owner_diff_resolutions=len(plan.owner_diff_resolutions),
            excluded_rels=len(plan.excluded_relationship_paths),
            excluded_rel_props=len(plan.excluded_relationship_property_paths),
            cardinality_one_diff_resolutions=len(plan.cardinality_one_diff_resolutions),
            carry_over_base_rel_props=len(plan.carry_over_base_relationship_properties),
            carry_over_diff_rel_props=len(plan.carry_over_diff_relationship_properties),
        )

        log.info("Discovering affected node UUIDs")
        affected_node_uuids = await self.diff_repository.get_affected_node_uuids(
            diff_branch_name=self.source_branch.name,
            tracking_id=tracking_id,
            exclude_kinds=excluded_kinds,
        )
        self._merge_started = True

        log.info("Running bulk node existence merge")
        await self._bulk_merge_node_existence(at=at, plan=plan, excluded_kinds=excluded_kinds)

        log.info("Running bulk relationship edge merge")
        await self._bulk_merge_relationship_edges(at=at, plan=plan, excluded_kinds=excluded_kinds)

        log.info("Running bulk cardinality-one resolution merge")
        await self._bulk_merge_cardinality_one_resolution(at=at, plan=plan)

        log.info("Running bulk attribute property edge merge")
        await self._bulk_merge_attribute_property_edges(at=at, plan=plan, excluded_kinds=excluded_kinds)

        log.info("Running bulk relationship property edge merge")
        await self._bulk_merge_relationship_property_edges(at=at, plan=plan, excluded_kinds=excluded_kinds)

        log.info("Running bulk owner edge merge")
        await self._bulk_merge_ownership_edges(at=at, plan=plan)
        await self._apply_owner_diff_resolutions(at=at, plan=plan, user_id=user_id)

        if affected_node_uuids:
            for i in range(0, len(affected_node_uuids), self.metadata_batch_size):
                batch_uuids = affected_node_uuids[i : i + self.metadata_batch_size]
                log.info(f"Updating metadata for batch {i // self.metadata_batch_size + 1} ({len(batch_uuids)} nodes)")
                metadata_query = await DiffMergeMetadataQuery.init(
                    db=self.db,
                    branch=self.source_branch,
                    at=at,
                    target_branch=self.destination_branch,
                    node_uuids=batch_uuids,
                )
                await metadata_query.execute(db=self.db)

        deleted_node_uuids = await self.diff_repository.get_affected_node_uuids(
            diff_branch_name=self.source_branch.name,
            tracking_id=tracking_id,
            include_actions=[DiffAction.REMOVED],
            exclude_kinds=excluded_kinds,
        )
        log.info(
            "Re-evaluating branch-agnostic retirement for merged deletions",
            candidates=len(deleted_node_uuids),
        )
        if deleted_node_uuids:
            await self._retire_agnostic_fields_of_deleted_nodes(node_uuids=deleted_node_uuids, at=at, user_id=user_id)

        log.info("Graph merge complete")

    @retry_db_transaction(name="merge_retire_agnostic_fields")
    async def _retire_agnostic_fields_of_deleted_nodes(
        self, node_uuids: list[str], at: Timestamp, user_id: str = SYSTEM_USER_ID
    ) -> None:
        """Re-evaluate retention for the nodes whose deletion this merge carried to the destination.

        The merge itself is never the release trigger: the query re-runs the retention predicate over
        these candidates and closes only the global edges no branch can still reach, so a node another
        branch still reads keeps its branch-agnostic values open. A failure propagates and fails the
        merge.
        """
        for i in range(0, len(node_uuids), self.metadata_batch_size):
            batch_uuids = node_uuids[i : i + self.metadata_batch_size]
            retirement_query = await RetireNodeAgnosticFieldsQuery.init(
                db=self.db, node_uuids=batch_uuids, at=at, user_id=user_id
            )
            await retirement_query.execute(db=self.db)
            retired = retirement_query.get_data()
            log.info(
                "Branch-agnostic retirement re-evaluated for merged deletions",
                deleted_nodes=len(batch_uuids),
                edges_closed=retired.edges_closed,
                at=at.to_string(),
            )

    @retry_db_transaction(name="bulk_merge_node_existence")
    async def _bulk_merge_node_existence(
        self, at: Timestamp, plan: MergeExclusionPlan, excluded_kinds: Sequence[str]
    ) -> None:
        query = await BulkMergeNodeExistenceQuery.init(
            db=self.db,
            branch=self.source_branch,
            at=at,
            target_branch=self.destination_branch,
            excluded_node_uuids=plan.excluded_node_uuids,
            excluded_kinds=excluded_kinds,
        )
        await query.execute(db=self.db)

    @retry_db_transaction(name="bulk_merge_relationship_edges")
    async def _bulk_merge_relationship_edges(
        self, at: Timestamp, plan: MergeExclusionPlan, excluded_kinds: Sequence[str]
    ) -> None:
        query = await BulkMergeRelationshipEdgesQuery.init(
            db=self.db,
            branch=self.source_branch,
            at=at,
            target_branch=self.destination_branch,
            excluded_node_uuids=plan.excluded_node_uuids,
            excluded_kinds=excluded_kinds,
            excluded_relationship_paths=plan.excluded_relationship_paths,
        )
        await query.execute(db=self.db)

    @retry_db_transaction(name="bulk_merge_cardinality_one_resolution")
    async def _bulk_merge_cardinality_one_resolution(self, at: Timestamp, plan: MergeExclusionPlan) -> None:
        if (
            not plan.cardinality_one_diff_resolutions
            and not plan.carry_over_base_relationship_properties
            and not plan.carry_over_diff_relationship_properties
        ):
            log.info("No cardinality-one resolutions or relationship properties to carry over, skipping this step")
            return
        query = await BulkMergeCardinalityOneResolutionQuery.init(
            db=self.db,
            branch=self.source_branch,
            at=at,
            target_branch=self.destination_branch,
            cardinality_one_diff_resolutions=plan.cardinality_one_diff_resolutions,
            carry_over_base_relationship_properties=plan.carry_over_base_relationship_properties,
            carry_over_diff_relationship_properties=plan.carry_over_diff_relationship_properties,
        )
        await query.execute(db=self.db)

    @retry_db_transaction(name="bulk_merge_attribute_property_edges")
    async def _bulk_merge_attribute_property_edges(
        self, at: Timestamp, plan: MergeExclusionPlan, excluded_kinds: Sequence[str]
    ) -> None:
        query = await BulkMergeAttributePropertyEdgesQuery.init(
            db=self.db,
            branch=self.source_branch,
            at=at,
            target_branch=self.destination_branch,
            excluded_node_uuids=plan.excluded_node_uuids,
            excluded_kinds=excluded_kinds,
            excluded_attribute_property_paths=plan.excluded_attribute_property_paths,
        )
        await query.execute(db=self.db)

    @retry_db_transaction(name="bulk_merge_relationship_property_edges")
    async def _bulk_merge_relationship_property_edges(
        self, at: Timestamp, plan: MergeExclusionPlan, excluded_kinds: Sequence[str]
    ) -> None:
        query = await BulkMergeRelationshipPropertyEdgesQuery.init(
            db=self.db,
            branch=self.source_branch,
            at=at,
            target_branch=self.destination_branch,
            excluded_node_uuids=plan.excluded_node_uuids,
            excluded_kinds=excluded_kinds,
            excluded_relationship_paths=plan.excluded_relationship_paths,
            excluded_relationship_property_paths=plan.excluded_relationship_property_paths,
        )
        await query.execute(db=self.db)

    @retry_db_transaction(name="bulk_merge_ownership_edges")
    async def _bulk_merge_ownership_edges(self, at: Timestamp, plan: MergeExclusionPlan) -> None:
        query = BulkMergeOwnershipEdgesQuery(
            branch=self.source_branch,
            at=at,
            target_branch=self.destination_branch,
            excluded_node_uuids=plan.excluded_node_uuids,
            excluded_owner_holders=plan.excluded_owner_holders,
        )
        await query.execute(db=self.db)

    @retry_db_transaction(name="merge_owner_diff_resolutions")
    async def _apply_owner_diff_resolutions(self, at: Timestamp, plan: MergeExclusionPlan, user_id: str) -> None:
        repository = OwnershipRepository(db=self.db, branch=self.destination_branch, at=None)
        for resolution in plan.owner_diff_resolutions:
            # The destination branch can delete the node after the last diff update.
            written = await repository.write(
                node_id=resolution.node_uuid,
                holder=resolution.holder,
                state=StoredOwnerState(owner_ids=resolution.owner_ids),
                write_branch=self.destination_branch,
                at=at,
                user_id=user_id,
                skip_inactive=True,
                keep_deleted_owners=True,
            )
            if not written:
                log.warning(
                    "Skipping the owner resolution of a node that is not active on the destination branch",
                    node_id=resolution.node_uuid,
                    holder=resolution.holder,
                )

    async def rollback(self, merge_started_at: Timestamp, step_timestamps: Sequence[Timestamp] = ()) -> None:
        """Reverse every destination-branch write stamped at or after the merge start.

        Safe because of the merge write-block: while the merge window is open the merge flow is the
        only writer on the destination branch, so everything stamped in the window is the merge's
        own work (graph merge and schema migrations alike). Also restores the updated_at/updated_by
        snapshots taken when the merge bumped them. Idempotent, and a no-op when this instance
        never began writing the merge.

        Args:
            step_timestamps: The timestamp of each step of the merge that started; the writes on the global branch
                and the vertex metadata are reversed only at the merge start and at these timestamps.

        """
        if not self._merge_started:
            return
        await self.rollbacker.rollback(
            target_branch=self.destination_branch,
            ats=[merge_started_at, *step_timestamps],
            scope=RollbackScope.SINCE_TIMESTAMP,
        )
