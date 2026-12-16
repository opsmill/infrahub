from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, NoReturn, Protocol

from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.query.rollback import RollbackScope
from infrahub.exceptions import MigrationError, SchemaUpdateRollbackError
from infrahub.log import get_logger

if TYPE_CHECKING:
    import logging
    from collections.abc import Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.models import SchemaBranchHash, SchemaDiff, SchemaUpdateMigrationInfo
    from infrahub.core.rollback import GraphRollbacker
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.migration_runner import SchemaUpdateMigrationRunner
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase


_default_log = get_logger()


@dataclass(frozen=True)
class WorkflowMigrations:
    """Run the migrations of a schema update as a workflow, under the context of the request that started it."""

    context: InfrahubContext


@dataclass(frozen=True)
class DirectMigrations:
    """Run the migrations of a schema update in the process that applies it, with no request context."""

    context: ClassVar[None] = None


MigrationsRun = WorkflowMigrations | DirectMigrations


class SchemaUpdateFinalStep(Protocol):
    """The last step of a schema update, which runs after the schema is saved and the migrations succeed."""

    async def __call__(self) -> None: ...


class SchemaUpdateCoordinator:
    """Coordinates schema updates and migrations with unified timestamps and rollback on failure.

    This class encapsulates the logic for:
    1. Updating schema in the database with a unified timestamp
    2. Running migrations through its migration runner
    3. Rolling back all changes on failure
    4. Restoring registry state and branch hash
    """

    def __init__(
        self,
        db: InfrahubDatabase,
        schema_manager: SchemaManager,
        rollbacker: GraphRollbacker,
        migration_runner: SchemaUpdateMigrationRunner,
        logger: logging.Logger | logging.LoggerAdapter[logging.Logger] | None = None,
    ) -> None:
        """Initialize the coordinator.

        Args:
            db: Database connection
            schema_manager: Schema manager for updating schema in DB and registry
            rollbacker: Reverses database writes when a schema update fails
            migration_runner: Runs the migrations of the update, directly or through the workflow service
            logger: Logger to use (defaults to module logger)

        """
        self.db = db
        self.schema_manager = schema_manager
        self.rollbacker = rollbacker
        self.migration_runner = migration_runner
        self.log = logger or _default_log

    async def execute(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        rollback_schema: SchemaBranch,
        candidate_schema: SchemaBranch,
        at: Timestamp,
        context: InfrahubContext | None = None,
        diff: SchemaDiff | None = None,
        migrations: list[SchemaUpdateMigrationInfo] | None = None,
        limit: list[str] | None = None,
        update_db: bool = True,
        user_id: str = SYSTEM_USER_ID,
        manage_rollback: bool = True,
        step_id: str | None,
        final_step: SchemaUpdateFinalStep | None = None,
        node_scope: MigrationNodeScope | None = None,
        operation_ats: Sequence[Timestamp] = (),
    ) -> str:
        """Execute the schema update with migrations and rollback on failure.

        Args:
            branch: Branch being updated
            origin_schema: Schema the migrations compare the candidate against
            rollback_schema: Schema restored into the registry when the update fails. This is the
                schema the branch itself had before the update, which is not the migration baseline
                whenever the branch carries changes of its own: a rebase compares against the common
                ancestor but must restore the schema the branch itself had.
            candidate_schema: New schema to apply
            at: Timestamp for all operations (enables atomic rollback)
            context: Infrahub context (required when the migrations run through the workflow service)
            diff: Schema diff for update_schema_branch (optional, for incremental updates)
            migrations: List of migrations to run
            limit: Limit schema update to specific items
            update_db: Whether to update the database; the registry is always updated
            user_id: User ID for all operations
            manage_rollback: When True (default), this coordinator handles its own rollback on
                failure (DB rollback + registry restore). When False, exceptions propagate without
                triggering internal rollback.
            step_id: The step of a schema application that the migrations report to, or None when they report to none
            final_step: Runs after the schema is saved and the migrations succeed; when it raises, the update
                is rolled back like a failed migration
            node_scope: The nodes that the migrations run on, or None to run them on every node; the schema
                is saved whatever the scope
            operation_ats: Timestamps of the earlier writes of the same operation, whose vertices keep their
                previous metadata when the migrations change them; the schema save does not read them

        Returns:
            The updated schema hash

        Raises:
            RuntimeError: When migrations must run through the workflow service but the context is not provided.
            MigrationError: If migrations fail and rollback completes
            SchemaUpdateRollbackError: If the update fails and its rollback does not complete
            Exception: Original exception if migrations fail via exception, or the exception of `final_step`

        """
        if migrations and context is None and self.migration_runner.requires_context:
            raise RuntimeError("A context is required to run the migrations through the workflow service")

        # Captured before the update mutates the branch, so a rollback can restore them literally
        # instead of recomputing (which would stamp schema_changed_at with the rollback time).
        origin_schema_changed_at = branch.schema_changed_at
        origin_schema_hash = branch.schema_hash

        # Step 1: Update schema in DB and registry
        try:
            updated_hash = await self._update_schema(
                branch=branch,
                candidate_schema=candidate_schema,
                at=at,
                diff=diff,
                limit=limit,
                update_db=update_db,
                user_id=user_id,
            )
        except Exception as exc:
            if manage_rollback:
                await self._handle_failure_and_rollback(
                    branch=branch,
                    rollback_schema=rollback_schema,
                    origin_schema_changed_at=origin_schema_changed_at,
                    origin_schema_hash=origin_schema_hash,
                    at=at,
                    phase="update",
                    exception=exc,
                    error_msgs=[],
                )
            raise

        # Step 2: Run migrations
        if migrations:
            error_msgs, exception = await self.migration_runner.run(
                branch=branch,
                origin_schema=origin_schema,
                candidate_schema=candidate_schema,
                at=at,
                migrations=migrations,
                context=context,
                user_id=user_id,
                step_id=step_id,
                node_scope=node_scope,
                operation_ats=operation_ats,
            )

            if error_msgs or exception is not None:
                if manage_rollback:
                    await self._handle_failure_and_rollback(
                        branch=branch,
                        rollback_schema=rollback_schema,
                        origin_schema_changed_at=origin_schema_changed_at,
                        origin_schema_hash=origin_schema_hash,
                        at=at,
                        phase="migration",
                        exception=exception,
                        error_msgs=error_msgs,
                    )
                if exception:
                    raise exception
                raise MigrationError(message=",\n".join(error_msgs))

        # Step 3: Run the final step of the caller
        if final_step is not None:
            try:
                await final_step()
            except Exception as exc:
                if manage_rollback:
                    await self._handle_failure_and_rollback(
                        branch=branch,
                        rollback_schema=rollback_schema,
                        origin_schema_changed_at=origin_schema_changed_at,
                        origin_schema_hash=origin_schema_hash,
                        at=at,
                        phase="final step",
                        exception=exc,
                        error_msgs=[],
                    )
                raise

        return updated_hash

    async def _update_schema(
        self,
        branch: Branch,
        candidate_schema: SchemaBranch,
        at: Timestamp,
        diff: SchemaDiff | None,
        limit: list[str] | None,
        update_db: bool,
        user_id: str,
    ) -> str:
        """Update schema in the registry, and in the database when `update_db` is set.

        Args:
            branch: The branch being updated
            candidate_schema: The new schema to apply
            at: Timestamp for DB operations
            diff: Schema diff for incremental updates
            limit: Limit to specific schema items
            update_db: If True, update DB via update_schema_branch.

        Returns:
            The updated schema hash

        """
        if update_db:
            await self.schema_manager.update_schema_branch(
                schema=candidate_schema,
                db=self.db,
                branch=branch.name,
                diff=diff,
                limit=limit,
                update_db=True,
                at=at,
                user_id=user_id,
            )
        self.schema_manager.set_schema_branch(name=branch.name, schema=candidate_schema)

        branch.update_schema_hash()
        self.log.info("Schema has been updated", extra={"branch": branch.name, "hash": branch.active_schema_hash.main})
        await branch.save(db=self.db, user_id=user_id)

        return candidate_schema.get_hash()

    async def _rollback(self, branch: Branch, at: Timestamp) -> None:
        """Rollback all changes made at the unified timestamp.

        Scoped to the exact timestamp: the branch is not write-blocked during a schema update, so
        other writers may have stamped later writes that must survive the rollback.
        """
        await self.rollbacker.rollback(
            target_branch=branch,
            ats=[at],
            scope=RollbackScope.AT_TIMESTAMP,
        )

    async def _restore_registry_state(
        self,
        branch: Branch,
        rollback_schema: SchemaBranch,
        origin_schema_changed_at: str | None,
        origin_schema_hash: SchemaBranchHash | None,
    ) -> None:
        """Restore original schema in registry and reset the branch hash to its pre-update value."""
        self.schema_manager.set_schema_branch(name=branch.name, schema=rollback_schema)
        branch.schema_hash = origin_schema_hash
        branch.schema_changed_at = origin_schema_changed_at
        await branch.save(db=self.db)

    async def _handle_failure_and_rollback(
        self,
        branch: Branch,
        rollback_schema: SchemaBranch,
        origin_schema_changed_at: str | None,
        origin_schema_hash: SchemaBranchHash | None,
        at: Timestamp,
        phase: str,
        exception: Exception | None,
        error_msgs: list[str],
    ) -> NoReturn:
        """Log, roll back the schema update, and raise. Never returns.

        Raises:
            SchemaUpdateRollbackError: When the rollback or the restore of the registry and the branch hash raises.
            MigrationError: Raised after a rollback that completed, wrapping the original exception or aggregated error
                messages.

        """
        if exception:
            self.log.error(
                f"Schema {phase} failed, beginning rollback",
                extra={"branch": branch.name, "error": str(exception)},
            )
        elif error_msgs:
            self.log.error(
                f"Schema {phase} returned errors, beginning rollback",
                extra={"branch": branch.name, "errors": error_msgs},
            )
        else:
            self.log.error(
                f"Schema {phase} failed with no diagnostic information, beginning rollback",
                extra={"branch": branch.name},
            )

        try:
            await self._rollback(branch=branch, at=at)
            await self._restore_registry_state(
                branch=branch,
                rollback_schema=rollback_schema,
                origin_schema_changed_at=origin_schema_changed_at,
                origin_schema_hash=origin_schema_hash,
            )
        # The rollback reads and writes the database and the registry, which raise many types, and each one leaves
        # part of the update in place.
        except Exception as rollback_exc:
            self.log.exception("Schema rollback did not complete", extra={"branch": branch.name})
            raise SchemaUpdateRollbackError(branch_name=branch.name, error=str(rollback_exc)) from rollback_exc
        self.log.info("Schema rollback completed", extra={"branch": branch.name})

        if exception:
            raise exception
        raise MigrationError(message=",\n".join(error_msgs))
