from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from infrahub.core.schema_change.difference_builder import SCHEMA_DIFFERENCE_ERRORS
from infrahub.core.schema_change.record_errors import RECORD_WRITE_ERRORS
from infrahub.core.schema_change.repository import RebasedSchemaChange
from infrahub.database import is_retriable_db_error
from infrahub.exceptions import (
    RebaseSchemaChangeRecordsError,
    SchemaAttributeRenameChainError,
    SchemaNameReusedError,
)
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema_change.difference_builder import SchemaDifferenceOperationBuilder
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.protocols import StoredSchemaReader
    from infrahub.core.schema_change.replay.planner import PlannedStep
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
    """Writes what a rebase changes in the applied schema changes of its branch."""

    async def rewrite_applied_schema_changes(
        self, *, branch: str, schema_changes: Sequence[RebasedSchemaChange], version: int, parent_id: str | None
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
        difference_builder: SchemaDifferenceOperationBuilder,
        records_graph_version: int,
    ) -> None:
        """Build the updater on the transaction of one rebase.

        Args:
            store: Writes the records with the transaction of the rebase.
            version_resolver: Reads the versions with the transaction of the rebase.
            schema_reader: Reads the schemas with the transaction of the rebase, so it reads the rebased schema.
            records_graph_version: The graph version below which the stored schema changes of a branch are replaced.

        """
        self.store = store
        self.version_resolver = version_resolver
        self.schema_reader = schema_reader
        self.difference_builder = difference_builder
        self.records_graph_version = records_graph_version

    async def update_from_steps(
        self, *, branch: Branch, default_branch: Branch, rebase_at: Timestamp, steps: Sequence[PlannedStep]
    ) -> None:
        """Update the stored schema changes of a branch that was rebased at `rebase_at` with the steps of a plan.

        Each schema change keeps the operations that its step applies, in the names of the step. It loses those that the
        step left out, and is removed when the step left out all of them. The ones that are kept follow the last schema
        change of the default branch at `rebase_at`. A branch whose graph version is lower than the version of the
        records, or that has none, gets its schema changes that are not staged replaced by the difference between the
        schema of the default branch at `rebase_at` and its rebased schema; its staged schema change is kept.

        Args:
            branch: The branch after its rebase, with the graph version that it had before.
            steps: The steps that apply the schema changes of the branch, one for each, in the order of their versions.

        Raises:
            RebaseSchemaChangeRecordsError: When the difference between the two schemas cannot be stated as schema
                changes, before any write, or when a write of the records fails.
            Neo4jError: When a write of the records fails with an error that a new transaction can clear, so that the
                owner of the transaction can run it again.

        """
        if self._is_older_than_records(branch=branch):
            await self._replace_schema_changes(branch=branch, default_branch=default_branch, rebase_at=rebase_at)
            return
        await self._rewrite_schema_changes(
            branch=branch,
            schema_changes=[
                RebasedSchemaChange(
                    schema_change_id=step.schema_change.schema_change_id,
                    operations=step.operations,
                    operation_positions=step.operation_positions,
                )
                for step in steps
            ],
        )

    def _is_older_than_records(self, *, branch: Branch) -> bool:
        return branch.graph_version is None or branch.graph_version < self.records_graph_version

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
                reason=(
                    f"The schema changes of the branch {branch.name} could not be built from its schema during its "
                    f"rebase: {self._difference_error_text(error=exc)}"
                ),
                advice=REUSED_NAME_REBASE_ADVICE
                if isinstance(exc, SchemaAttributeRenameChainError | SchemaNameReusedError)
                else None,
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
            if is_retriable_db_error(exc):
                raise
            # The text of a database error can hold the query and its parameters, so only the log holds it.
            log.exception(
                "Could not write the schema change records of the branch during its rebase", branch=branch.name
            )
            raise self._write_error(branch=branch) from exc

    async def _rewrite_schema_changes(self, *, branch: Branch, schema_changes: Sequence[RebasedSchemaChange]) -> None:
        if not schema_changes:
            return
        version = await self.version_resolver.resolve_first(branch=branch)
        try:
            await self.store.rewrite_applied_schema_changes(
                branch=branch.name,
                schema_changes=schema_changes,
                version=version.version,
                parent_id=version.parent_id,
            )
        except RECORD_WRITE_ERRORS as exc:
            if is_retriable_db_error(exc):
                raise
            # The text of a database error can hold the query and its parameters, so only the log holds it.
            log.exception(
                "Could not write the schema change records of the branch during its rebase", branch=branch.name
            )
            raise self._write_error(branch=branch) from exc

    def _difference_error_text(self, *, error: Exception) -> str:
        """Return the text of an error that building the difference raised, which names the renames when the branch reused a name."""
        if isinstance(error, SchemaAttributeRenameChainError):
            attributes = ", ".join(f"'{name}'" for name in error.attributes)
            return (
                f"The branch renamed the attributes {attributes} of '{error.kind}' so that one of them took the name "
                "that another one had."
            )
        if isinstance(error, SchemaNameReusedError):
            return f"The branch freed the kind name '{error.kind}' and gave it to another kind."
        return str(error)

    def _write_error(self, *, branch: Branch) -> RebaseSchemaChangeRecordsError:
        return RebaseSchemaChangeRecordsError(
            reason=f"The schema change records of the branch {branch.name} could not be written during its rebase."
        )
