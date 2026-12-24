from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.merge.constraints import report_validation_error, without_constraints
from infrahub.core.validators.determiner import build_constraint_validator_determiner
from infrahub.core.validators.models.validate_migration import SchemaValidateMigrationData
from infrahub.exceptions import ValidationError

if TYPE_CHECKING:
    from collections.abc import Sequence
    from logging import Logger, LoggerAdapter

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import EnrichedDiffRootMetadata
    from infrahub.core.diff.repository.repository import DiffRepository
    from infrahub.core.merge.schema_analyzer import MergeSchemaAnalyzer
    from infrahub.core.models import SchemaUpdateConstraintInfo, SchemaUpdateMigrationInfo
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema.update_coordinator import SchemaUpdateCoordinator
    from infrahub.core.schema_change.replay.validation_runner import MigrationValidator
    from infrahub.core.timestamp import Timestamp
    from infrahub.core.validators.constraint_merge import ConstraintInfoMerger
    from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData
    from infrahub.database import InfrahubDatabase
    from infrahub.lock import InfrahubLockRegistry


@dataclass(frozen=True)
class SchemasBeforeRebase:
    """The two schemas that the migrations of a rebase start from, read before the rebase moves the branch."""

    common_ancestor: SchemaBranch
    """The schema that both branches had when the branch was created or last rebased."""

    branch: SchemaBranch
    """The schema of the branch from before the rebase, which a failure of the migrations restores."""


class CombinedSchemaRebaser:
    """Validates the data of one branch before its rebase and migrates the branch afterwards, from the schema changes of both branches at once.

    The rebase calls the three methods in their order: the validation of the constraints before it takes the graph
    lock, the read of the two schemas under that lock and before it moves the branch, and the migrations once the
    branch is moved.
    """

    def __init__(
        self,
        *,
        db: InfrahubDatabase,
        branch: Branch,
        diff_repository: DiffRepository,
        schema_analyzer: MergeSchemaAnalyzer,
        schema_manager: SchemaManager,
        schema_update_coordinator: SchemaUpdateCoordinator,
        constraint_merger: ConstraintInfoMerger,
        migration_validator: MigrationValidator,
        lock_registry: InfrahubLockRegistry,
        log: Logger | LoggerAdapter[Logger],
    ) -> None:
        self.db = db
        self.branch = branch
        self.diff_repository = diff_repository
        self.schema_analyzer = schema_analyzer
        self.schema_manager = schema_manager
        self.schema_update_coordinator = schema_update_coordinator
        self.constraint_merger = constraint_merger
        self.migration_validator = migration_validator
        self.lock_registry = lock_registry
        self.log = log

    async def validate_constraints(self, *, diff: EnrichedDiffRootMetadata) -> None:
        """Refuse the rebase for data that the schema after the rebase refuses.

        The rebase time is the end time of the diff.

        Raises:
            ValidationError: When a node violates a constraint, or when the validation of a constraint raised.

        """
        node_diff_field_summaries = await self.diff_repository.get_node_field_summaries(
            diff_branch_name=diff.diff_branch_name, diff_id=diff.uuid
        )

        candidate_schema = await self.schema_analyzer.get_candidate_schema()
        determiner = build_constraint_validator_determiner(db=self.db, branch=self.branch, at=diff.to_time)
        data_diff_constraints = await determiner.get_constraints(
            schema_branch=candidate_schema, node_diffs=node_diff_field_summaries
        )

        # A schema that differs between the two branches is validated in full before the rebase moves the branch.
        schema_diff_constraints: list[SchemaUpdateConstraintInfo] = []
        source_constraints: list[SchemaUpdateConstraintInfo] = []
        if self.branch.schema_differs_from_default_branch:
            schema_diff_constraints = await self.schema_analyzer.calculate_validations(target_schema=candidate_schema)
            source_constraints = await self.schema_analyzer.calculate_source_validations(target_schema=candidate_schema)
        current_data_constraints = self.constraint_merger.merge(candidate_schema, source_constraints)
        constraints = without_constraints(
            constraints=self.constraint_merger.merge(candidate_schema, data_diff_constraints, schema_diff_constraints),
            excluded=current_data_constraints,
        )
        await self._validate_rebase_constraints(
            candidate_schema=candidate_schema,
            constraints=constraints,
            current_data_constraints=current_data_constraints,
        )

    async def read_schemas_before_move(self) -> SchemasBeforeRebase | None:
        """Return the two schemas that the migrations start from, or nothing when the branch has the schema of the default branch.

        Both are read under the graph lock and before the rebase moves the branch: the common ancestor is read at the
        `branched_from` of the branch, which the rebase moves, and the schema to restore must hold a schema update
        that ended while the check ran.
        """
        if not self.branch.schema_differs_from_default_branch:
            return None
        return SchemasBeforeRebase(
            common_ancestor=(await self.schema_analyzer.get_common_ancestor_schema()).duplicate(),
            branch=self.schema_manager.get_schema_branch(name=self.branch.name).duplicate(),
        )

    async def migrate(
        self, *, schemas: SchemasBeforeRebase | None, rebase_at: Timestamp, context: InfrahubContext, user_id: str
    ) -> list[SchemaUpdateMigrationInfo]:
        """Load the schema that the rebased branch stores, and run the migrations that it needs.

        The migrations run at the microsecond after the rebase time. A failure rolls back what they wrote and restores
        the schema of the branch from before the rebase, and leaves the branch rebased.

        Args:
            schemas: The two schemas read before the rebase moved the branch. With none, nothing runs.
            rebase_at: The rebase time.
            context: The context of the request that started the rebase.
            user_id: The account that the rebase runs as.

        Returns:
            The migrations that ran.

        Raises:
            MigrationError: When a migration failed.

        """
        if schemas is None:
            return []
        # A registry refresh also writes this process's schema registry, so it must not run alongside.
        async with self.lock_registry.local_schema_lock():
            self.log.info("Running migrations")
            rebased_schema = await self.schema_manager.load_schema_from_db(db=self.db, branch=self.branch)
            migrations = await self.schema_analyzer.calculate_migrations(target_schema=rebased_schema)
            # A rollback of the migrations reverts by timestamp, so they must not share the time of the graph rebase.
            migration_at = rebase_at.add(microseconds=1)
            await self.schema_update_coordinator.execute(
                branch=self.branch,
                origin_schema=schemas.common_ancestor,
                rollback_schema=schemas.branch,
                candidate_schema=rebased_schema,
                at=migration_at,
                context=context,
                migrations=migrations,
                update_db=False,
                user_id=user_id,
                manage_rollback=True,
                step_id=None,
            )
            self.log.info("Migrations completed")
        return migrations

    async def _validate_rebase_constraints(
        self,
        *,
        candidate_schema: SchemaBranch,
        constraints: list[SchemaUpdateConstraintInfo],
        current_data_constraints: list[SchemaUpdateConstraintInfo],
    ) -> None:
        """Check the constraints, reading the default branch's current data for ``current_data_constraints``.

        Raises:
            ValidationError: When a node violates one of the constraints, or when the validation of one of them raised.

        """
        responses: list[SchemaValidatorPathResponseData] = []
        for batch, is_isolated in ((constraints, True), (current_data_constraints, False)):
            if batch:
                responses.extend(
                    await self.migration_validator.validate(
                        message=SchemaValidateMigrationData(
                            branch=self.branch,
                            schema_branch=candidate_schema,
                            constraints=batch,
                            is_isolated=is_isolated,
                        )
                    )
                )
        error_messages = self._rebase_constraint_error_messages(responses=responses)
        if error_messages:
            raise ValidationError(",\n".join(error_messages))

    def _rebase_constraint_error_messages(self, *, responses: Sequence[SchemaValidatorPathResponseData]) -> list[str]:
        """Return one message for each validation that raised, without its error, and for each node that violates a constraint."""
        error_messages: list[str] = []
        for response in responses:
            path = response.schema_path
            constraint = f"constraint {response.constraint_name} {path.field_name} {path.property_name}"
            if response.error is not None:
                error_messages.append(report_validation_error(response=response))
            error_messages.extend(
                f"{violation.message} for {constraint} and node {violation.node_id} {violation.node_kind}"
                for violation in response.violations
            )
        return error_messages
