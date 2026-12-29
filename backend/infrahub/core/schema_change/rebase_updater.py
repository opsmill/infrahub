from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from infrahub.core.schema_change.record_errors import RECORD_WRITE_ERRORS
from infrahub.core.schema_change.repository import RebasedSchemaChange
from infrahub.database import is_retriable_db_error
from infrahub.exceptions import RebaseSchemaChangeRecordsError
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.version_resolver import SchemaChangeVersionResolver

log = get_logger()


class RebaseSchemaChangeStore(Protocol):
    """Writes what a rebase changes in the applied schema changes of its branch."""

    async def rewrite_applied_schema_changes(
        self, *, branch: str, schema_changes: Sequence[RebasedSchemaChange], version: int, parent_id: str | None
    ) -> None: ...


class BuiltSchemaChangeStore(Protocol):
    """Gives a branch the schema changes that a rebase built for it, which the application of the rebase owns until then."""

    async def give_built_schema_changes_to_branch(
        self, *, application_id: str, schema_change_ids: Sequence[str], branch: str
    ) -> None: ...


class RebaseSchemaChangeUpdater:
    """Brings the stored schema changes of a branch in line with the schema that its rebase gives it."""

    def __init__(
        self,
        store: RebaseSchemaChangeStore,
        built_change_store: BuiltSchemaChangeStore,
        version_resolver: SchemaChangeVersionResolver,
    ) -> None:
        """Build the updater on the transaction of one rebase.

        Args:
            store: Writes the records with the transaction of the rebase.
            built_change_store: Writes the records with the transaction of the rebase.
            version_resolver: Reads the versions with the transaction of the rebase.

        """
        self.store = store
        self.built_change_store = built_change_store
        self.version_resolver = version_resolver

    async def update_from_steps(self, *, application_id: str, branch: Branch, steps: Sequence[PlannedStep]) -> None:
        """Update the stored schema changes of a rebased branch with the steps of a plan.

        The branch gets the schema changes that were built for it, those without a version. Each schema change then
        keeps the operations that its step applies, in the names of the step. It loses those that the step left out,
        and is removed when the step left out all of them. The ones that are kept follow, in the order of the steps, the
        last schema change of the default branch at the rebase time.

        Args:
            application_id: The application of the rebase, which owns the schema changes that were built.
            branch: The branch after its rebase, whose `branched_from` is the rebase time.
            steps: The steps that apply the schema changes of the branch, one for each, in the order in which the
                branch applied them.

        Raises:
            RebaseSchemaChangeRecordsError: When a write of the records fails.
            Neo4jError: When a write of the records fails with an error that a new transaction can clear, so that the
                owner of the transaction can run it again.

        """
        if steps:
            await self._write_records(application_id=application_id, branch=branch, steps=steps)

    async def _write_records(self, *, application_id: str, branch: Branch, steps: Sequence[PlannedStep]) -> None:
        version = await self.version_resolver.resolve_first(branch=branch)
        try:
            await self.built_change_store.give_built_schema_changes_to_branch(
                application_id=application_id,
                schema_change_ids=[
                    step.schema_change.schema_change_id for step in steps if step.schema_change.version is None
                ],
                branch=branch.name,
            )
            await self.store.rewrite_applied_schema_changes(
                branch=branch.name,
                schema_changes=[
                    RebasedSchemaChange(
                        schema_change_id=step.schema_change.schema_change_id,
                        operations=step.operations,
                        operation_positions=step.operation_positions,
                    )
                    for step in steps
                ],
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
            raise RebaseSchemaChangeRecordsError(
                f"The schema change records of the branch {branch.name} could not be written during its rebase."
            ) from exc
