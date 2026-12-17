from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from neo4j.exceptions import DatabaseError as Neo4jDatabaseError
from neo4j.exceptions import DriverError

from infrahub.core.constants import SYSTEM_USER_ID, MetadataOptions
from infrahub.core.manager import NodeManager
from infrahub.core.recompute.bulk_write import WrittenNode, send_node_updated_event
from infrahub.core.timestamp import Timestamp
from infrahub.database import is_retriable_db_error, retry_db_transaction
from infrahub.events.constants import NodeMutationOrigin
from infrahub.exceptions import DatabaseError, QueryTimeoutError
from infrahub.log import get_run_logger
from infrahub.utilities.chunks import chunked

from .data_reader import ProfileDataReader

if TYPE_CHECKING:
    from collections.abc import Collection

    from infrahub.core.branch import Branch
    from infrahub.core.merge.recompute_coalescing import RecomputeChainSubmitter
    from infrahub.core.node import Node
    from infrahub.database import InfrahubDatabase
    from infrahub.events.models import EventContext
    from infrahub.services.adapters.event import InfrahubEventService

    from .node_applier import NodeProfilesApplier

_DATABASE_FAILURES = (DatabaseError, QueryTimeoutError, DriverError, Neo4jDatabaseError)


@dataclass(frozen=True)
class AppliedNode:
    node: Node
    fields: tuple[str, ...]
    """The fields that the profiles changed, and the derived values of the node that the save recomputed."""


@dataclass(frozen=True)
class AppliedChunk:
    applied: list[AppliedNode]
    failed_node_ids: list[str]


class NodeProfilesRefresher:
    """Re-apply the assigned profiles to nodes and templates, then recompute the values that read them."""

    def __init__(
        self,
        db: InfrahubDatabase,
        event_service: InfrahubEventService,
        chain: RecomputeChainSubmitter,
        applier_class: type[NodeProfilesApplier],
        transaction_chunk_size: int = 100,
    ) -> None:
        self.db = db
        self.event_service = event_service
        self.chain = chain
        self.applier_class = applier_class
        self.transaction_chunk_size = transaction_chunk_size

    async def refresh(
        self, branch: Branch, node_ids: list[str], context: EventContext, known_profile_ids: Collection[str] = ()
    ) -> list[str]:
        """Refresh the profiles of ``node_ids`` and return the ids of the nodes that could not be refreshed.

        ``known_profile_ids`` are profiles that the nodes can have lost, so that the lists of sources that hold one of
        them are cleared.

        Raises:
            DatabaseError: If the database cannot be reached.
            QueryTimeoutError: If a query of the refresh times out.
            DriverError: If the driver loses the connection to the database.
            Neo4jError: If the database itself fails, or a transient failure remains after the retries.

        """
        user_id = context.account_id or SYSTEM_USER_ID
        written: list[WrittenNode] = []
        failed_node_ids: list[str] = []
        try:
            async with self.db.start_session() as session:
                for chunk in chunked(node_ids, self.transaction_chunk_size):
                    result = await self._apply_chunk_or_each_node(
                        db=session, branch=branch, node_ids=chunk, user_id=user_id, known_profile_ids=known_profile_ids
                    )
                    failed_node_ids.extend(result.failed_node_ids)
                    # Record the committed chunk before its events, so a failed send still recomputes its readers.
                    written.extend(
                        WrittenNode(node_id=applied.node.get_id(), kind=applied.node.get_kind(), fields=applied.fields)
                        for applied in result.applied
                    )
                    for applied in result.applied:
                        await send_node_updated_event(
                            event_service=self.event_service,
                            node=applied.node,
                            fields=list(applied.fields),
                            branch=branch,
                            context=context,
                            origin=NodeMutationOrigin.RECOMPUTE,
                        )
        finally:
            # A rerun sees no change on committed chunks, so their readers recompute even when a later chunk fails.
            await self.chain.submit(written=written, branch=branch.name, context=context, depth=0)
        return failed_node_ids

    async def _apply_chunk_or_each_node(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        node_ids: list[str],
        user_id: str,
        known_profile_ids: Collection[str],
    ) -> AppliedChunk:
        log = get_run_logger()
        try:
            return await self._apply_in_transaction(
                db=db, branch=branch, node_ids=node_ids, user_id=user_id, known_profile_ids=known_profile_ids
            )
        # The transaction rolled back, so the chunk can be applied again without the nodes that fail.
        except Exception as exc:
            # One node at a time cannot clear these, and the transaction already retried the retriable ones.
            if isinstance(exc, _DATABASE_FAILURES) or is_retriable_db_error(exc):
                raise
            if len(node_ids) == 1:
                log.warning(f"Skipping the profile refresh of {node_ids[0]}: {exc}", exc_info=True)
                return AppliedChunk(applied=[], failed_node_ids=list(node_ids))
            log.info(
                f"Refreshing the profiles of {len(node_ids)} nodes one by one, after their chunk failed: {exc}",
                exc_info=True,
            )

        applied: list[AppliedNode] = []
        failed_node_ids: list[str] = []
        for node_id in node_ids:
            result = await self._apply_chunk_or_each_node(
                db=db, branch=branch, node_ids=[node_id], user_id=user_id, known_profile_ids=known_profile_ids
            )
            applied.extend(result.applied)
            failed_node_ids.extend(result.failed_node_ids)
        return AppliedChunk(applied=applied, failed_node_ids=failed_node_ids)

    @retry_db_transaction(name="profile_refresh")
    async def _apply_in_transaction(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        node_ids: list[str],
        user_id: str,
        known_profile_ids: Collection[str],
    ) -> AppliedChunk:
        applied: list[AppliedNode] = []
        async with db.start_transaction() as dbt:
            # Loaded inside the retried transaction, so that a retry never starts from nodes a failed attempt changed.
            nodes = await NodeManager.get_many(
                db=dbt, ids=node_ids, branch=branch, include_metadata=MetadataOptions.SOURCE
            )
            # Only the peer ids of this relationship are read, so a prefetch that skips the profile source is safe.
            await NodeManager.prefetch_relationships(db=dbt, nodes=nodes.values(), names={"profiles"}, branch=branch)
            reader = ProfileDataReader(db=dbt, branch=branch)
            # One read of every field for each set of profiles, so nodes that take different fields share it.
            for node in nodes.values():
                profile_rels = await node.get_relationship(name="profiles").get_relationships(db=dbt)
                await reader.read_every_field(
                    schema=node.get_schema(), profile_ids=[rel.peer_id for rel in profile_rels if rel.peer_id]
                )
            applier = self.applier_class(db=dbt, branch=branch, profile_data_reader=reader)
            await applier.read_stored_sources(node_ids=list(nodes))
            for node in nodes.values():
                profile_fields = await applier.apply_profiles(
                    node=node, check_sources=True, known_profile_ids=known_profile_ids
                )
                if not profile_fields:
                    continue
                saved_at = Timestamp()
                await node.save(db=dbt, user_id=user_id, fields=profile_fields, at=saved_at)
                await applier.store_sources(node=node, user_id=user_id, at=saved_at)
                fields = tuple(sorted(set(profile_fields) | set(node.node_changelog.updated_fields)))
                applied.append(AppliedNode(node=node, fields=fields))

        missing_node_ids = [node_id for node_id in node_ids if node_id not in nodes]
        if missing_node_ids:
            get_run_logger().warning(
                f"Skipping the profile refresh of {', '.join(missing_node_ids)}: not found on branch {branch.name}"
            )
        return AppliedChunk(applied=applied, failed_node_ids=missing_node_ids)
