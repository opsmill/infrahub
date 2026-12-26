from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.query.node_agnostic_retirement import NodesToCheckForGlobalEdgesQuery, RetireNodeAgnosticFieldsQuery
from infrahub.core.schema_change.factory import build_rebase_schema_change_updater
from infrahub.database import retry_db_transaction

from .constants import RETIREMENT_BATCH_SIZE

if TYPE_CHECKING:
    from logging import Logger, LoggerAdapter

    from infrahub.core.branch import Branch
    from infrahub.core.diff.merger.exclusion_plan import OwnerDiffResolution
    from infrahub.core.ownership.models import HolderKey, StoredOwnerState
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase

    from .protocols import OwnerListResolutionReader


@dataclass(frozen=True)
class BeforeMoveReading:
    """What a rebase reads before it moves the edges of the branch, because the move changes what these reads return."""

    owner_lists: list[tuple[str, HolderKey, StoredOwnerState]]
    """The node, the holder and the owner state that the branch stores, for each owner list or source list that the branch keeps."""

    node_uuids_to_check: list[str]
    """The nodes whose branch-agnostic fields may have no branch left that reads them, once the branch is rebased."""


class BranchedFromMover:
    """Moves the `branched_from` of a rebased branch, with the writes that must commit together with it.

    The database session must not be in a transaction, because the move opens its own.
    """

    def __init__(
        self,
        *,
        db: InfrahubDatabase,
        default_branch: Branch,
        schema_manager: SchemaManager,
        owner_list_resolution_reader: OwnerListResolutionReader,
        log: Logger | LoggerAdapter[Logger],
    ) -> None:
        self.db = db
        self.default_branch = default_branch
        self.schema_manager = schema_manager
        self.owner_list_resolution_reader = owner_list_resolution_reader
        self.log = log

    async def read_before_move(
        self,
        *,
        branch: Branch,
        previous_branched_from: Timestamp,
        rebase_at: Timestamp,
    ) -> BeforeMoveReading:
        """Return what the move writes again or checks, read while the edges of the branch are still at their place.

        Args:
            branch: The branch to rebase.
            previous_branched_from: The `branched_from` of the branch from before the rebase.
            rebase_at: The rebase time.

        """
        nodes_to_check_query = await NodesToCheckForGlobalEdgesQuery.init(
            db=self.db, branch_name=self.default_branch.name, from_time=previous_branched_from, to_time=rebase_at
        )
        await nodes_to_check_query.execute(db=self.db)
        resolutions = await self.owner_list_resolution_reader.read(branch=branch)
        return BeforeMoveReading(
            owner_lists=await self._read_branch_owner_lists(branch=branch, resolutions=resolutions, at=rebase_at),
            node_uuids_to_check=nodes_to_check_query.get_node_uuids(),
        )

    async def move(
        self,
        *,
        branch: Branch,
        reading: BeforeMoveReading,
        previous_branched_from: Timestamp,
        rebase_at: Timestamp,
        user_id: str,
    ) -> None:
        """Set the `branched_from` of the branch to the rebase time and save the branch, in one transaction with three other writes.

        The transaction also writes again the owner lists that the branch keeps, updates the stored schema changes of
        the branch, and closes the branch-agnostic edges that no branch reads any more. The `branched_from` of the
        branch object is set before the transaction commits, so a failure leaves the new value on the object.

        A transaction that fails with a transient error of the database, such as a deadlock, runs again from its first
        write, up to the retry limit of the database settings.

        Args:
            branch: The branch to rebase, whose edges already start at the rebase time.
            reading: What was read before the edges of the branch moved.
            previous_branched_from: The `branched_from` of the branch from before the rebase.
            rebase_at: The rebase time.
            user_id: The account that the rebase runs as.

        """
        await self._move_in_transaction(
            branch=branch,
            reading=reading,
            previous_branched_from=previous_branched_from,
            rebase_at=rebase_at,
            user_id=user_id,
        )

    @retry_db_transaction(name="rebase_branched_from_move")
    async def _move_in_transaction(
        self,
        *,
        branch: Branch,
        reading: BeforeMoveReading,
        previous_branched_from: Timestamp,
        rebase_at: Timestamp,
        user_id: str,
    ) -> None:
        """Run the transaction of the move, again as a whole after a transient error of the database."""
        async with self.db.start_transaction() as dbt:
            branch.branched_from = rebase_at.to_string()
            await branch.save(db=dbt, user_id=user_id)
            await self._write_branch_owner_lists(
                db=dbt, branch=branch, owner_lists=reading.owner_lists, at=rebase_at, user_id=user_id
            )
            schema_change_updater = build_rebase_schema_change_updater(
                db=dbt,
                default_branch_name=self.default_branch.name,
                schema_reader=DatabaseStoredSchemaReader(db=dbt, schema_manager=self.schema_manager),
            )
            await schema_change_updater.update(
                branch=branch,
                default_branch=self.default_branch,
                previous_branched_from=previous_branched_from,
                rebase_at=rebase_at,
            )
            await self._retire_agnostic_fields_of_base_changes(
                db=dbt, node_uuids=reading.node_uuids_to_check, at=rebase_at, user_id=user_id
            )

    async def _read_branch_owner_lists(
        self, *, branch: Branch, resolutions: list[OwnerDiffResolution], at: Timestamp
    ) -> list[tuple[str, HolderKey, StoredOwnerState]]:
        """Return the owner state that the branch stores for each holder, with the mark of a copy from a template."""
        if not resolutions:
            return []
        stored = await OwnershipRepository(db=self.db, branch=branch, at=at).read(
            node_ids=sorted({resolution.node_uuid for resolution in resolutions}), attributes=True
        )
        return [
            (resolution.node_uuid, resolution.holder, stored[resolution.node_uuid].get(resolution.holder))
            for resolution in resolutions
            if resolution.node_uuid in stored
        ]

    async def _write_branch_owner_lists(
        self,
        *,
        db: InfrahubDatabase,
        branch: Branch,
        owner_lists: list[tuple[str, HolderKey, StoredOwnerState]],
        at: Timestamp,
        user_id: str,
    ) -> None:
        """Write the owner lists of the branch again after the rebase.

        An owner list is a set of edges, so after the rebase the branch also reads the owners that the default branch
        added. The write hides them on the branch.
        """
        if not owner_lists:
            return
        self.log.info(f"Writing again {len(owner_lists)} owner or source lists that the branch keeps")
        repository = OwnershipRepository(db=db, branch=branch, at=None)
        for node_id, holder, state in owner_lists:
            await repository.write(
                node_id=node_id,
                holder=holder,
                state=state,
                write_branch=branch,
                at=at,
                user_id=user_id,
                skip_inactive=True,
            )

    async def _retire_agnostic_fields_of_base_changes(
        self, *, db: InfrahubDatabase, node_uuids: list[str], at: Timestamp, user_id: str
    ) -> None:
        """Re-evaluate branch-agnostic retention for the base-branch changes this rebase absorbs.

        Look at every object deleted, or whose pool-reserved attribute lost its owning edge, as part of this
        rebase and check the global edges of each object's fields, closing them on the global branch if the
        field is no longer reachable from any branch.

        Must run after the branch has been rebased.

        Args:
            db: The transaction that moves the `branched_from` of the branch.
            node_uuids: The nodes deleted on the base branch within the rebased window, and those whose
                pool-reserved attribute lost its owning edge there.
            at: The rebase timestamp; closed edges are stamped with it.
            user_id: The account the rebase runs as, recorded on the edges the re-evaluation closes.

        """
        if not node_uuids:
            return
        self.log.info(
            f"Re-evaluating branch-agnostic retirement for {len(node_uuids)} nodes changed on the base branch"
        )
        for batch_start in range(0, len(node_uuids), RETIREMENT_BATCH_SIZE):
            batch_uuids = node_uuids[batch_start : batch_start + RETIREMENT_BATCH_SIZE]
            retirement_query = await RetireNodeAgnosticFieldsQuery.init(
                db=db, node_uuids=batch_uuids, at=at, user_id=user_id
            )
            await retirement_query.execute(db=db)
            retired = retirement_query.get_data()
            self.log.info(
                "Branch-agnostic retirement re-evaluated for base-branch changes: "
                f"candidates={len(batch_uuids)} edges_closed={retired.edges_closed} at={at.to_string()}"
            )
