from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.exceptions import MigrationError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.schema.migration_runner import SchemaUpdateMigrationRunner
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.core.timestamp import Timestamp


class StepMigrator:
    """Runs the migrations of a planned candidate on the branch that a step writes, and saves no schema."""

    def __init__(self, migration_runner: SchemaUpdateMigrationRunner) -> None:
        self.migration_runner = migration_runner

    async def migrate(
        self,
        *,
        step_id: str,
        origin_schema: SchemaBranch,
        candidate: SchemaCandidate,
        target_branch: Branch,
        at: Timestamp,
        node_scope: MigrationNodeScope,
        operation_ats: Sequence[Timestamp],
        context: InfrahubContext,
        user_id: str,
    ) -> None:
        """Run the migrations of the candidate, or nothing when it has none.

        Raises:
            MigrationError: When the migrations return errors.
            Exception: The error that stopped the migrations, as it is.

        """
        if not candidate.validation.migrations:
            return
        error_messages, exception = await self.migration_runner.run(
            branch=target_branch,
            origin_schema=origin_schema,
            candidate_schema=candidate.schema,
            at=at,
            migrations=candidate.validation.migrations,
            context=context,
            user_id=user_id,
            step_id=step_id,
            node_scope=node_scope,
            operation_ats=operation_ats,
        )
        if exception is not None:
            raise exception
        if error_messages:
            raise MigrationError(message=",\n".join(error_messages))
