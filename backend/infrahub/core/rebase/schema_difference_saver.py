from __future__ import annotations

from typing import TYPE_CHECKING, override

from infrahub.core.schema.constants import StoredSchemaProcessing
from infrahub.core.schema_change.replay.step_runner import StepSchemaSaver

from .protocols import StoredSchemaStore

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.models import SchemaDiff
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.replay.step_migrator import StepMigrator
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase

    from .stored_schema_updater import StoredSchemaUpdater


class DatabaseStoredSchemaStore(StoredSchemaStore):
    def __init__(self, db: InfrahubDatabase, schema_manager: SchemaManager) -> None:
        self.db = db
        self.schema_manager = schema_manager

    @override
    async def read(self, *, branch: Branch) -> SchemaBranch:
        return await self.schema_manager.load_schema_from_db(
            db=self.db, branch=branch, processing=StoredSchemaProcessing.NONE
        )

    @override
    async def save(
        self, *, schema: SchemaBranch, diff: SchemaDiff, branch: Branch, at: Timestamp, user_id: str
    ) -> None:
        await self.schema_manager.update_schema_to_db(
            schema=schema, db=self.db, diff=diff, user_id=user_id, at=at, branch=branch
        )


class SchemaDifferenceSaver(StepSchemaSaver):
    """Writes to the stored schema of a rebased branch only what differs from the plan, then runs the migrations of the step."""

    def __init__(
        self,
        schema_store: StoredSchemaStore,
        schema_updater: StoredSchemaUpdater,
        step_migrator: StepMigrator,
    ) -> None:
        self.schema_store = schema_store
        self.schema_updater = schema_updater
        self.step_migrator = step_migrator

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
        """Save what the step changes in the stored schema, then migrate the nodes.

        A step whose planned values are all stored writes no schema.

        Raises:
            ValueError: When the step holds no candidate.
            MigrationError: When the migrations return errors.
            Exception: The error of the read, of the save or of the migrations, as it is.

        """
        if step.origin_schema is None or step.candidate is None:
            schema_change = step.schema_change
            raise ValueError(
                f"The step of the schema change {schema_change.summary} (version {schema_change.version}) has no "
                "candidate to save"
            )
        stored_schema = await self.schema_store.read(branch=target_branch)
        updated_schema = self.schema_updater.update(stored_schema=stored_schema, step=step)
        diff = stored_schema.diff(other=updated_schema)
        if diff.all:
            await self.schema_store.save(schema=updated_schema, diff=diff, branch=target_branch, at=at, user_id=user_id)
        await self.step_migrator.migrate(
            step_id=step_id,
            origin_schema=step.origin_schema,
            candidate=step.candidate,
            target_branch=target_branch,
            at=at,
            node_scope=node_scope,
            operation_ats=operation_ats,
            context=context,
            user_id=user_id,
        )
