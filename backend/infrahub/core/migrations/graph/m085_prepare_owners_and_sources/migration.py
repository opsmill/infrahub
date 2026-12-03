from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.migrations.shared import ArbitraryMigration, MigrationInput, MigrationResult
from infrahub.core.ownership.queries import NoOwnerVertexCreateQuery
from infrahub.core.ownership.report import RepositoryOwnersReportQuery

from .queries import (
    CloseLinkOwnerEdgesQuery,
    CloseRepositoryOwnerEdgesQuery,
    HideGlobalLinkOwnersQuery,
    HideGlobalRepositoryOwnersQuery,
    HideLinkOwnersOnBranchesQuery,
    HideReplacedBranchAttributeOwnersQuery,
    HideReplacedBranchAttributeSourcesQuery,
    HideRepositoryOwnersOnBranchesQuery,
)

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


class Migration085(ArbitraryMigration):
    """Prepare the stored owners and sources for several owners and sources on each node, attribute and relationship.

    Each step finds nothing to change on a second run, so a run after a failure starts again from the first step.
    """

    name: str = "085_prepare_owners_and_sources"
    description: str = "Hide replaced owners and sources, close repository and link owners, create the NoOwner vertex"
    minimum_version: int = 84

    async def validate_migration(self, db: InfrahubDatabase) -> MigrationResult:  # noqa: ARG002
        return MigrationResult()

    async def execute(self, migration_input: MigrationInput) -> MigrationResult:
        try:
            await self._hide_replaced_branch_attribute_owners(migration_input=migration_input)
            nb_closed = await self._close_repository_owner_edges(migration_input=migration_input)
            # before any owner write, so that two writes at the same time cannot each create one
            query = await NoOwnerVertexCreateQuery.init(db=migration_input.db)
            await query.execute(db=migration_input.db)
            nb_closed += await self._close_link_owner_edges(migration_input=migration_input)
        # reported through the result so the runner prints it against this migration
        except Exception as exc:  # noqa: BLE001
            return MigrationResult(errors=[str(exc)])
        return MigrationResult(nbr_migrations_executed=nb_closed)

    @staticmethod
    async def _hide_replaced_branch_attribute_owners(migration_input: MigrationInput) -> None:
        db = migration_input.db
        for query_class in (HideReplacedBranchAttributeOwnersQuery, HideReplacedBranchAttributeSourcesQuery):
            query = await query_class.init(db=db, at=migration_input.at, user_id=migration_input.user_id)
            await query.execute(db=db)

    @staticmethod
    async def _close_repository_owner_edges(migration_input: MigrationInput) -> int:
        db = migration_input.db
        # The close ends these owners, so the operator keeps their list from the log.
        report_query = await RepositoryOwnersReportQuery.init(db=db)
        await report_query.execute(db=db)
        rows = report_query.get_rows()
        migration_input.console.log(
            f"Attributes that a repository owns, before the close: {sum(row.nb_attributes for row in rows)}"
        )
        for row in rows:
            migration_input.console.log(
                f"  {row.node_kind}.{row.attribute_name}, repository {row.repository_id} ({row.repository_kind}),"
                f" branch {row.branch}: {row.nb_attributes}"
            )
        close_query = await CloseRepositoryOwnerEdgesQuery.init(
            db=db, at=migration_input.at, user_id=migration_input.user_id
        )
        await close_query.execute(db=db)
        # The close commits in batches, so its counts are printed before a later query can fail.
        closed_edges = close_query.get_closed_edges()
        nb_closed = sum(nb_edges for _, _, nb_edges in closed_edges)
        migration_input.console.log(f"Closed {nb_closed} owner edge(s) from attributes to repositories.")
        for repository_id, repository_kind, nb_edges in closed_edges:
            migration_input.console.log(f"  repository {repository_id} ({repository_kind}): {nb_edges}")
        # The hide queries read the `to` times that the close sets.
        for query_class in (HideRepositoryOwnersOnBranchesQuery, HideGlobalRepositoryOwnersQuery):
            query = await query_class.init(db=db, at=migration_input.at, user_id=migration_input.user_id)
            await query.execute(db=db)
        return nb_closed

    @staticmethod
    async def _close_link_owner_edges(migration_input: MigrationInput) -> int:
        db = migration_input.db
        close_query = await CloseLinkOwnerEdgesQuery.init(db=db, at=migration_input.at, user_id=migration_input.user_id)
        await close_query.execute(db=db)
        # The close commits in batches, so its counts are printed before a later query can fail.
        closed_edges = close_query.get_closed_edges()
        nb_closed = sum(nb_edges for _, _, nb_edges in closed_edges)
        migration_input.console.log(f"Closed {nb_closed} owner edge(s) from links.")
        for identifier, branch, nb_edges in closed_edges:
            migration_input.console.log(f"  relationship {identifier}, branch {branch}: {nb_edges}")
        # The hide queries read the `to` times that the close sets.
        for query_class in (HideLinkOwnersOnBranchesQuery, HideGlobalLinkOwnersQuery):
            query = await query_class.init(db=db, at=migration_input.at, user_id=migration_input.user_id)
            await query.execute(db=db)
        return nb_closed
