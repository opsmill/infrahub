from __future__ import annotations

from typing import TYPE_CHECKING, override

from infrahub.core.schema_change.replay.step_migrator import StepMigrator

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.migration_runner import SchemaUpdateMigrationRunner
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.core.timestamp import Timestamp


class RebaseStepMigrator(StepMigrator):
    """Loads the schema of a planned candidate into the registry for the rebased branch, then runs its migrations."""

    def __init__(self, migration_runner: SchemaUpdateMigrationRunner, schema_manager: SchemaManager) -> None:
        super().__init__(migration_runner=migration_runner)
        self.schema_manager = schema_manager

    @override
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
        """Set the registry schema of the branch to the planned schema, without its absent kinds, and migrate the nodes.

        Raises:
            MigrationError: When the migrations return errors.
            Exception: The error that stopped the migrations, as it is.

        """
        # A migration reads the schema of its branch from the registry, which holds an earlier schema until now.
        registry_schema = candidate.schema.duplicate(name=target_branch.name)
        registry_schema.process_nodes_state(include_stored=True)
        self.schema_manager.set_schema_branch(name=target_branch.name, schema=registry_schema)
        await super().migrate(
            step_id=step_id,
            origin_schema=origin_schema,
            candidate=candidate,
            target_branch=target_branch,
            at=at,
            node_scope=node_scope,
            operation_ats=operation_ats,
            context=context,
            user_id=user_id,
        )
