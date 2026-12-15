from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from infrahub.core.schema_change.difference_builder import SCHEMA_DIFFERENCE_ERRORS
from infrahub.core.schema_change.record_errors import RECORD_WRITE_ERRORS
from infrahub.core.schema_change.replay.name_mover import OwnSideNames
from infrahub.core.schema_change.repository import AppliedSchemaChangeRange
from infrahub.exceptions import (
    RebaseSchemaChangeRecordsError,
    SchemaAttributeRenameChainError,
    SchemaNameReusedError,
)
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema_change.difference_builder import SchemaDifferenceOperationBuilder
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.protocols import StoredSchemaReader
    from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineageBuilder
    from infrahub.core.schema_change.replay.name_mover import SchemaOperationNameMover
    from infrahub.core.schema_change.repository import AppliedSchemaChanges
    from infrahub.core.schema_change.version_resolver import SchemaChangeVersionResolver
    from infrahub.core.timestamp import Timestamp

log = get_logger()

# A rebase cannot state changes that reuse a name as schema changes, but a new branch stores each schema load in order
# and a merge applies such changes when each one has a load of its own.
REUSED_NAME_REBASE_ADVICE = (
    "Make the branch's changes again on a new branch, and make each change that reuses a name in a separate "
    "schema load."
)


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
        store: RebaseSchemaChangeStore,
        version_resolver: SchemaChangeVersionResolver,
        schema_reader: StoredSchemaReader,
        name_mover: SchemaOperationNameMover,
        lineage_builder: SchemaNameLineageBuilder,
        difference_builder: SchemaDifferenceOperationBuilder,
        records_graph_version: int,
    ) -> None:
        """Build the updater on the transaction of one rebase.

        Args:
            store: Reads and writes the records with the transaction of the rebase.
            version_resolver: Reads the versions with the transaction of the rebase.
            schema_reader: Reads the schemas with the transaction of the rebase, so it reads the rebased schema.
            records_graph_version: The graph version below which the stored schema changes of a branch are replaced.

        """
        self.store = store
        self.version_resolver = version_resolver
        self.schema_reader = schema_reader
        self.name_mover = name_mover
        self.lineage_builder = lineage_builder
        self.difference_builder = difference_builder
        self.records_graph_version = records_graph_version

    async def update(
        self,
        *,
        branch: Branch,
        default_branch: Branch,
        previous_branched_from: Timestamp,
        rebase_at: Timestamp,
    ) -> None:
        """Update the stored schema changes of a branch that was rebased at `rebase_at`.

        A branch whose graph version is lower than the version of the records, or that has none, gets its schema
        changes that are not staged replaced by the difference between the schema of the default branch at
        `rebase_at` and its rebased schema; its staged schema change is kept. Any other branch gets the kinds,
        attributes and relationships that the default branch renamed since `previous_branched_from` renamed in the
        operations of its applied schema changes.

        Args:
            branch: The branch after its rebase, with the graph version that it had before.

        Raises:
            RebaseSchemaChangeRecordsError: When the difference between the two schemas cannot be stated as schema
                changes, before any write, when a stored record cannot be read, or when a write of the records fails.

        """
        if branch.graph_version is None or branch.graph_version < self.records_graph_version:
            await self._replace_schema_changes(branch=branch, default_branch=default_branch, rebase_at=rebase_at)
            return
        await self._move_operation_names(
            branch=branch,
            default_branch=default_branch,
            previous_branched_from=previous_branched_from,
            rebase_at=rebase_at,
        )

    async def _replace_schema_changes(self, *, branch: Branch, default_branch: Branch, rebase_at: Timestamp) -> None:
        # The rebased branch holds the default branch's schema as of the rebase, not a load that committed after it.
        default_branch_schema = await self.schema_reader.load_schema(branch=default_branch, at=rebase_at)
        rebased_schema = await self.schema_reader.load_schema(branch=branch)
        try:
            operation_groups = self.difference_builder.build(
                start_schema=default_branch_schema, end_schema=rebased_schema
            )
        except SCHEMA_DIFFERENCE_ERRORS as exc:
            raise RebaseSchemaChangeRecordsError(
                f"The schema changes of the branch {branch.name} could not be built from its schema during its "
                f"rebase: {self._difference_error_text(error=exc)}"
            ) from exc

        version = await self.version_resolver.resolve_first(branch=branch)
        try:
            await self.store.replace_with_upgrade_schema_change(
                branch=branch.name,
                operation_groups=operation_groups,
                version=version.version,
                parent_id=version.parent_id,
                at=rebase_at,
            )
        except RECORD_WRITE_ERRORS as exc:
            # The text of a database error can hold the query and its parameters, so only the log holds it.
            log.exception(
                "Could not write the schema change records of the branch during its rebase", branch=branch.name
            )
            raise self._write_error(branch=branch) from exc

    async def _move_operation_names(
        self, *, branch: Branch, default_branch: Branch, previous_branched_from: Timestamp, rebase_at: Timestamp
    ) -> None:
        try:
            applied = await self.store.list_applied_schema_changes(
                ranges=[
                    AppliedSchemaChangeRange(
                        branch=default_branch.name,
                        applied_after=previous_branched_from,
                        applied_at_or_before=rebase_at,
                    ),
                    AppliedSchemaChangeRange(branch=branch.name),
                ]
            )
        except ValueError as exc:
            raise RebaseSchemaChangeRecordsError(
                f"The schema change records of the branch {branch.name} could not be read during its rebase: {exc}"
            ) from exc
        lineage = self.lineage_builder.build(schema_changes=applied[default_branch.name].schema_changes)
        branch_schema_changes = applied[branch.name].schema_changes
        if not lineage.renamed() or not branch_schema_changes:
            return

        ancestor_schema = await self.schema_reader.load_schema(branch=default_branch, at=previous_branched_from)
        branch_lineage = self.lineage_builder.build(schema_changes=branch_schema_changes)
        moved_operations: dict[str, list[SchemaOperation]] = {}
        for schema_change in branch_schema_changes:
            operations = self.name_mover.move(
                operations=schema_change.operations,
                lineage=lineage,
                ancestor_schema=ancestor_schema,
                own_names=OwnSideNames.around(lineage=branch_lineage, schema_change_id=schema_change.schema_change_id),
            )
            if operations != list(schema_change.operations):
                moved_operations[schema_change.schema_change_id] = operations
        if not moved_operations:
            return

        try:
            await self.store.move_operation_names(branch=branch.name, operations_by_schema_change=moved_operations)
        except RECORD_WRITE_ERRORS as exc:
            # The text of a database error can hold the query and its parameters, so only the log holds it.
            log.exception(
                "Could not write the schema change records of the branch during its rebase", branch=branch.name
            )
            raise self._write_error(branch=branch) from exc

    def _difference_error_text(self, *, error: Exception) -> str:
        """Return the text of an error that building the difference raised, with the advice when the branch reused a name."""
        if isinstance(error, SchemaAttributeRenameChainError):
            attributes = ", ".join(f"'{name}'" for name in error.attributes)
            renames = (
                f"The branch renamed the attributes {attributes} of '{error.kind}' so that one of them took the name "
                "that another one had."
            )
        elif isinstance(error, SchemaNameReusedError):
            renames = f"The branch freed the kind name '{error.kind}' and gave it to another kind."
        else:
            return str(error)
        return f"{renames} {REUSED_NAME_REBASE_ADVICE}"

    def _write_error(self, *, branch: Branch) -> RebaseSchemaChangeRecordsError:
        return RebaseSchemaChangeRecordsError(
            f"The schema change records of the branch {branch.name} could not be written during its rebase."
        )
