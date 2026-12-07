from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from infrahub.core.schema_change.difference_builder import SCHEMA_DIFFERENCE_ERRORS
from infrahub.core.schema_change.record_errors import RECORD_WRITE_ERRORS
from infrahub.core.schema_change.repository import AppliedSchemaChangeRange
from infrahub.exceptions import RebaseSchemaChangeRecordsError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.difference_builder import SchemaDifferenceOperationBuilder
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineageBuilder
    from infrahub.core.schema_change.replay.name_mover import SchemaOperationNameMover
    from infrahub.core.schema_change.repository import AppliedSchemaChanges
    from infrahub.core.schema_change.version_resolver import SchemaChangeVersionResolver
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase


class RebaseSchemaChangeStore(Protocol):
    """Reads the applied schema changes of branches, and writes what a rebase changes in those of its branch."""

    async def list_applied_schema_changes(
        self, *, ranges: Sequence[AppliedSchemaChangeRange]
    ) -> dict[str, AppliedSchemaChanges]: ...

    async def move_operation_names(
        self, *, branch: str, operations_by_schema_change: Mapping[str, Sequence[SchemaOperation]]
    ) -> None: ...

    async def replace_with_upgrade_schema_change(
        self,
        *,
        branch: str,
        operation_groups: Sequence[Sequence[SchemaOperation]],
        version: int,
        parent_id: str | None,
        at: Timestamp,
    ) -> list[str]: ...


class RebaseSchemaChangeUpdater:
    """Brings the stored schema changes of a branch in line with the schema that its rebase gives it."""

    def __init__(
        self,
        records_for_session: Callable[[InfrahubDatabase], RebaseSchemaChangeStore],
        version_resolver_for_session: Callable[[InfrahubDatabase], SchemaChangeVersionResolver],
        name_mover: SchemaOperationNameMover,
        lineage_builder: SchemaNameLineageBuilder,
        difference_builder: SchemaDifferenceOperationBuilder,
        default_branch_name: str,
        records_graph_version: int,
    ) -> None:
        """Build the updater.

        Args:
            records_for_session: Builds the store on a database session, because the records are read and written
                with the transaction of the rebase.
            version_resolver_for_session: Builds the resolver on a database session, for the same reason.
            records_graph_version: The graph version below which the stored schema changes of a branch are replaced.

        """
        self.records_for_session = records_for_session
        self.version_resolver_for_session = version_resolver_for_session
        self.name_mover = name_mover
        self.lineage_builder = lineage_builder
        self.difference_builder = difference_builder
        self.default_branch_name = default_branch_name
        self.records_graph_version = records_graph_version

    async def update(
        self,
        *,
        db: InfrahubDatabase,
        branch: Branch,
        previous_branched_from: Timestamp,
        rebase_at: Timestamp,
        default_branch_schema: SchemaBranch,
        load_ancestor_schema: Callable[[], Awaitable[SchemaBranch]],
        load_rebased_schema: Callable[[], Awaitable[SchemaBranch]],
    ) -> None:
        """Update the stored schema changes of a branch that was rebased at `rebase_at`, with the transaction of that rebase.

        A branch whose graph version is lower than the version of the records, or that has none, gets its schema
        changes replaced by the difference between the schema of the default branch and its rebased schema. Any
        other branch gets the kinds, attributes and relationships that the default branch renamed since
        `previous_branched_from` renamed in its stored operations.

        Args:
            db: The transaction of the rebase, which every read and write of the records runs in.
            branch: The branch after its rebase, with the graph version that it had before.
            load_ancestor_schema: Reads the schema of the default branch at `previous_branched_from`; awaited only
                when a stored operation may name what the default branch renamed.
            load_rebased_schema: Reads the schema of the branch after its rebase; awaited only for a replacement.

        Raises:
            RebaseSchemaChangeRecordsError: When the difference between the two schemas cannot be stated as schema
                changes, before any write, or when a write of the records fails.

        """
        store = self.records_for_session(db)
        if branch.graph_version is None or branch.graph_version < self.records_graph_version:
            await self._replace_schema_changes(
                db=db,
                store=store,
                branch=branch,
                rebase_at=rebase_at,
                default_branch_schema=default_branch_schema,
                rebased_schema=await load_rebased_schema(),
            )
            return
        await self._move_operation_names(
            store=store,
            branch=branch,
            previous_branched_from=previous_branched_from,
            rebase_at=rebase_at,
            load_ancestor_schema=load_ancestor_schema,
        )

    async def _replace_schema_changes(
        self,
        *,
        db: InfrahubDatabase,
        store: RebaseSchemaChangeStore,
        branch: Branch,
        rebase_at: Timestamp,
        default_branch_schema: SchemaBranch,
        rebased_schema: SchemaBranch,
    ) -> None:
        try:
            operation_groups = self.difference_builder.build(
                start_schema=default_branch_schema, end_schema=rebased_schema
            )
        except SCHEMA_DIFFERENCE_ERRORS as exc:
            raise RebaseSchemaChangeRecordsError(
                f"The schema changes of the branch {branch.name} could not be built from its schema during its "
                f"rebase: {exc}"
            ) from exc

        version = await self.version_resolver_for_session(db).resolve_first(branch=branch)
        try:
            await store.replace_with_upgrade_schema_change(
                branch=branch.name,
                operation_groups=operation_groups,
                version=version.version,
                parent_id=version.parent_id,
                at=rebase_at,
            )
        except RECORD_WRITE_ERRORS as exc:
            raise self._write_error(branch=branch, error=exc) from exc

    async def _move_operation_names(
        self,
        *,
        store: RebaseSchemaChangeStore,
        branch: Branch,
        previous_branched_from: Timestamp,
        rebase_at: Timestamp,
        load_ancestor_schema: Callable[[], Awaitable[SchemaBranch]],
    ) -> None:
        applied = await store.list_applied_schema_changes(
            ranges=[
                AppliedSchemaChangeRange(
                    branch=self.default_branch_name,
                    applied_after=previous_branched_from,
                    applied_at_or_before=rebase_at,
                ),
                AppliedSchemaChangeRange(branch=branch.name),
            ]
        )
        lineage = self.lineage_builder.build(schema_changes=applied[self.default_branch_name].schema_changes)
        branch_schema_changes = applied[branch.name].schema_changes
        if not lineage.renamed() or not branch_schema_changes:
            return

        ancestor_schema = await load_ancestor_schema()
        moved_operations: dict[str, list[SchemaOperation]] = {}
        for schema_change in branch_schema_changes:
            operations = self.name_mover.move(
                operations=schema_change.operations, lineage=lineage, ancestor_schema=ancestor_schema
            )
            if operations != list(schema_change.operations):
                moved_operations[schema_change.schema_change_id] = operations
        if not moved_operations:
            return

        try:
            await store.move_operation_names(branch=branch.name, operations_by_schema_change=moved_operations)
        except RECORD_WRITE_ERRORS as exc:
            raise self._write_error(branch=branch, error=exc) from exc

    def _write_error(self, *, branch: Branch, error: Exception) -> RebaseSchemaChangeRecordsError:
        return RebaseSchemaChangeRecordsError(
            f"The schema change records of the branch {branch.name} could not be written during its rebase: {error}"
        )
