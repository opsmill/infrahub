from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, override

from infrahub.core.schema_change.enums import SchemaChangeSource
from infrahub.core.schema_change.replay.step_runner import StepSchemaSaver
from infrahub.exceptions import ValidationError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.models import SchemaDiff, SchemaUpdateMigrationInfo
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidateBuilder
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.timestamp import Timestamp


class StepSchemaUpdateExecutor(Protocol):
    """Saves a schema on a branch and runs its migrations, with every write stamped at one timestamp."""

    async def execute(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        rollback_schema: SchemaBranch,
        candidate_schema: SchemaBranch,
        at: Timestamp,
        context: InfrahubContext,
        diff: SchemaDiff,
        migrations: list[SchemaUpdateMigrationInfo],
        limit: list[str],
        user_id: str,
        manage_rollback: bool,
        step_id: str,
        node_scope: MigrationNodeScope,
        operation_ats: Sequence[Timestamp],
    ) -> str: ...


class SchemaCandidateSaver(StepSchemaSaver):
    """Applies the operations of a step to the registry schema of the target branch, then saves the result and runs its migrations."""

    def __init__(
        self,
        candidate_builder: SchemaCandidateBuilder,
        executor: StepSchemaUpdateExecutor,
        schema_manager: SchemaManager,
    ) -> None:
        self.candidate_builder = candidate_builder
        self.executor = executor
        self.schema_manager = schema_manager

    @override
    async def save_and_migrate(
        self,
        *,
        step_id: str,
        step: PlannedStep,
        target_branch: Branch,
        at: Timestamp,
        node_scope: MigrationNodeScope,
        operation_ats: Sequence[Timestamp],
        context: InfrahubContext,
        user_id: str,
    ) -> None:
        """Build the candidate of the step, save it and run its migrations.

        Raises:
            ValidationError: When the candidate has an error, before the save.
            Exception: The error of the save or of the migrations, as it is.

        """
        # The save finds the stored elements from the registry schema, which holds the IDs that the step before it saved.
        registry_schema = self.schema_manager.get_schema_branch(name=target_branch.name)
        candidate = self.candidate_builder.from_operations(
            branch_schema=registry_schema,
            operations=step.operations,
            default_branch_schema=registry_schema,
            enforce_update_support=step.schema_change.source != SchemaChangeSource.CORE_SCHEMA_UPDATE,
            operation_positions=step.operation_positions,
        )
        if candidate.validation.errors:
            raise ValidationError("; ".join(error.to_string() for error in candidate.validation.errors))
        # A copy, because the save changes the schema of the registry in place and the migrations read the schema from before it.
        origin_schema = registry_schema.duplicate_with_own_cache(name=target_branch.name)
        # A refresh of the registry deletes from its shared cache the node schemas that no registered schema uses.
        candidate_schema = candidate.schema.duplicate_with_own_cache(name=target_branch.name)
        await self.executor.execute(
            branch=target_branch,
            origin_schema=origin_schema,
            rollback_schema=origin_schema,
            candidate_schema=candidate_schema,
            at=at,
            context=context,
            diff=candidate.validation.diff,
            migrations=candidate.validation.migrations,
            limit=candidate.validation.diff.all,
            user_id=user_id,
            manage_rollback=False,
            step_id=step_id,
            node_scope=node_scope,
            operation_ats=operation_ats,
        )
