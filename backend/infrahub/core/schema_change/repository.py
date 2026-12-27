from __future__ import annotations

from dataclasses import dataclass
from operator import itemgetter
from typing import TYPE_CHECKING

from infrahub_sdk.uuidt import UUIDT

from infrahub.core.constants import NULL_VALUE, SYSTEM_USER_ID
from infrahub.core.models import SchemaBranchHash
from infrahub.core.schema_change.constants import SCHEMA_OPERATION_FORMAT_VERSION
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeMigrationStatus,
    SchemaChangeSource,
    SchemaChangeStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
)
from infrahub.core.schema_change.impact_repository import build_waiting_staged_impact
from infrahub.core.schema_change.models import (
    SchemaChange,
    SchemaChangeApplication,
    SchemaChangeMigration,
    SchemaChangeStep,
)
from infrahub.core.schema_change.operations import build_schema_change_summary
from infrahub.core.schema_change.queries.applied import (
    SchemaChangeAppliedListQuery,
    SchemaChangeAppliedVersionsQuery,
    SchemaChangeHighestVersionAtQuery,
    SchemaChangeHighestVersionQuery,
    StoredSchemaChangeProperties,
)
from infrahub.core.schema_change.queries.branch_deletion import SchemaChangeDeleteByBranchQuery
from infrahub.core.schema_change.queries.load import (
    SchemaChangeCreateQuery,
    SchemaChangeMarkAppliedQuery,
    SchemaChangeMarkFailedQuery,
)
from infrahub.core.schema_change.queries.migration import (
    SchemaChangeMigrationCreateQuery,
    SchemaChangeMigrationStatusUpdateQuery,
    SchemaChangeStepStatusQuery,
)
from infrahub.core.schema_change.queries.rebase import (
    SchemaChangeAppliedCreateQuery,
    SchemaChangeDeleteAppliedQuery,
    SchemaChangeDeleteLoadsOfBranchQuery,
    SchemaChangeRewriteQuery,
)
from infrahub.core.schema_change.queries.staged import (
    SchemaChangeStagedDiscardQuery,
    SchemaChangeStagedQuery,
    SchemaChangeStagedVersionQuery,
    SchemaChangeStageQuery,
)
from infrahub.core.schema_change.queries.staged_apply import (
    SchemaChangeRunningStagedApplyListQuery,
    SchemaChangeStagedApplyEndQuery,
    SchemaChangeStagedApplyMarkAppliedQuery,
    SchemaChangeStagedApplyStartQuery,
    SchemaChangeStagedApplyUpdateStartQuery,
)
from infrahub.core.schema_change.replay.planner import StoredSchemaChange
from infrahub.core.timestamp import Timestamp
from infrahub.database import retry_db_transaction
from infrahub.exceptions import BranchNotFoundError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.models import SchemaUpdateMigrationInfo
    from infrahub.core.query import Query
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.record_serializer import (
        RecordProperties,
        SchemaChangeRecordSerializer,
    )
    from infrahub.database import InfrahubDatabase


@dataclass(frozen=True)
class CreatedSchemaChange:
    schema_change_id: str
    application_id: str
    step_id: str


@dataclass(frozen=True)
class StartedApply:
    """The records of an apply of a staged schema change that started."""

    schema_change_id: str
    application_id: str
    step_id: str


@dataclass(frozen=True)
class RunningStagedApply:
    """An apply of a staged schema change whose application is running."""

    branch: str
    schema_change_id: str
    application_id: str
    step_id: str
    started_at: Timestamp
    """The time the apply started, which the grace period of a running apply counts from."""

    at: Timestamp
    """The timestamp of its step: that of the writes of the update once the update started, or else the start of the apply."""

    branch_schema_changed_at: Timestamp | None
    """The time the schema of the branch last changed before the apply; none when the branch had no such time."""

    has_unfinished_migration: bool
    """Whether a migration record of the step is waiting or running."""


@dataclass(frozen=True)
class StagedSchemaChange:
    schema_change_id: str
    impact_id: str
    """The ID of the running impact created with the staged schema change."""


@dataclass(frozen=True)
class StagedSchemaChangeState:
    schema_change: SchemaChange
    operations: tuple[SchemaOperation, ...]
    """The operations of the staged schema change, in their stored order."""

    running_apply_started_at: Timestamp | None
    """The time of the running application of an apply of the staged schema change; none when no apply of it is running."""


@dataclass(frozen=True)
class StagedSchemaVersion:
    """What the staged schema of a branch is built from: the branch's schema and its staged schema change."""

    schema_hash: str | None
    """The hash of the schema that the branch stores; none when the branch stores no hash."""

    default_branch_schema_hash: str | None
    """The hash of the schema that the default branch stores; none when it stores no hash."""

    schema_change_id: str | None
    """The ID of the staged schema change of the branch; none when the branch holds none."""


@dataclass(frozen=True)
class AppliedSchemaChangeVersion:
    schema_change_id: str
    version: int


@dataclass(frozen=True)
class AppliedSchemaChangeRange:
    """The applied schema changes of one branch to read, bounded by the time each one was applied."""

    branch: str
    applied_after: Timestamp | None = None
    applied_at_or_before: Timestamp | None = None


@dataclass(frozen=True)
class AppliedSchemaChanges:
    schema_changes: tuple[StoredSchemaChange, ...]
    """The applied schema changes of a branch inside a range, in version order."""

    highest_version: int | None
    """The highest applied version of the branch, outside the range too; none when the branch has applied none."""

    highest_version_at_or_before: int | None
    """The highest version that the branch applied at or before the upper bound of the range, before its lower bound too.

    It equals `highest_version` when the range has no upper bound, and is none when the branch had applied none.
    """


@dataclass(frozen=True)
class RebasedSchemaChange:
    """What a rebase leaves of an applied schema change of its branch.

    Raises:
        ValueError: When the number of stored positions is not the number of operations.

    """

    schema_change_id: str
    operations: tuple[SchemaOperation, ...]
    """The operations that the schema change keeps, in their order; empty for a schema change that the rebase removes."""

    operation_positions: tuple[int, ...]
    """The stored position, before the rebase, of each operation of `operations`."""

    def __post_init__(self) -> None:
        if len(self.operation_positions) != len(self.operations):
            raise ValueError("A rebased schema change needs one stored position for each operation")


REBASED_OPERATION_FIELDS = ("position", "kind", "element_name", "value", "previous_value")
"""The stored fields of an operation that a rebase can change: its position, and those that can name a kind or an element."""


def _read_stored_schema_hash(stored: str | None) -> str | None:
    """Return the main hash of a schema hash that a branch stores as JSON text, or none when it stores none."""
    if stored is None or stored == NULL_VALUE:
        return None
    return SchemaBranchHash.model_validate_json(stored).main


class SchemaChangeRepository:
    """The writes of a load, a rebase, a staging, a discard and an apply, the reads of the applied and staged schema changes, and the branch deletion.

    The ID of each record is its `uuid`, which is time-ordered. Each write is one statement; outside a transaction,
    a write that Neo4j rejects with a transient error runs again.
    """

    def __init__(self, db: InfrahubDatabase, serializer: SchemaChangeRecordSerializer) -> None:
        self.db = db
        self.serializer = serializer

    async def _write(self, query: Query) -> None:
        if self.db.is_transaction:
            # A failed statement aborts the caller's transaction, so only the caller that owns it can run it again.
            await query.execute(db=self.db)
            return
        await self._write_with_retry(query=query)

    @retry_db_transaction(name="schema_change_record_write")
    async def _write_with_retry(self, query: Query) -> None:
        await query.execute(db=self.db)

    async def create_schema_change(
        self,
        *,
        branch: str,
        operations: Sequence[SchemaOperation],
        at: Timestamp,
        user_id: str,
        source: SchemaChangeSource,
    ) -> CreatedSchemaChange:
        """Create a running schema change with its operations, and its running application of a load with one running step, at `at`.

        Every record is created at `at`, so a schema change is never applied before it was created.

        Raises:
            ValueError: When `operations` is empty.

        """
        created_at = at.to_string()
        schema_change = SchemaChange(
            uuid=str(UUIDT()),
            branch=branch,
            status=SchemaChangeStatus.RUNNING,
            source=source,
            summary=build_schema_change_summary(operations=operations),
            format_version=SCHEMA_OPERATION_FORMAT_VERSION,
            created_at=created_at,
            created_by=user_id,
            updated_at=created_at,
            updated_by=user_id,
        )
        stored_operations = [
            self.serializer.operation_to_record(
                uuid=str(UUIDT()), position=position, operation=operation, created_at=created_at, created_by=user_id
            )
            for position, operation in enumerate(operations)
        ]
        application = SchemaChangeApplication(
            uuid=str(UUIDT()),
            target_branch=branch,
            application_type=SchemaChangeApplicationType.LOAD,
            status=SchemaChangeApplicationStatus.RUNNING,
            at=created_at,
            created_at=created_at,
            created_by=user_id,
            updated_at=created_at,
            updated_by=user_id,
        )
        step = SchemaChangeStep(
            uuid=str(UUIDT()),
            position=0,
            direction=SchemaChangeStepDirection.DIRECT,
            status=SchemaChangeStepStatus.RUNNING,
            at=created_at,
            summary=schema_change.summary,
            source_schema_change_id=schema_change.uuid,
            left_out_operations=(),
            created_at=created_at,
            updated_at=created_at,
        )

        query = await SchemaChangeCreateQuery.init(
            db=self.db,
            schema_change_properties=self.serializer.schema_change_to_properties(record=schema_change),
            operation_properties=[
                self.serializer.operation_to_properties(record=operation) for operation in stored_operations
            ],
            application_properties=self.serializer.application_to_properties(record=application),
            step_properties=self.serializer.step_to_properties(record=step),
        )
        await self._write(query=query)
        return CreatedSchemaChange(
            schema_change_id=schema_change.uuid, application_id=application.uuid, step_id=step.uuid
        )

    async def stage_schema_change(
        self, *, branch: str, operations: Sequence[SchemaOperation], at: Timestamp, user_id: str
    ) -> StagedSchemaChange | None:
        """Store a staged schema change with its operations and a waiting impact, in place of the one the branch holds.

        The staged schema change that the branch holds is deleted in the same statement, with its operations and its
        impact. The new records are created at `at`; the schema change has no version, no step and no application.
        The caller does not stage on one branch twice at the same time: the statement locks nothing when the branch
        holds no staged schema change, so two stagings that run at the same time would each create one.

        Returns:
            The IDs of the records; none when the staged schema change that the branch holds has a running application
            of an apply, and then nothing is deleted or created.

        Raises:
            ValueError: When `operations` is empty.

        """
        created_at = at.to_string()
        schema_change = SchemaChange(
            uuid=str(UUIDT()),
            branch=branch,
            status=SchemaChangeStatus.STAGED,
            source=SchemaChangeSource.USER,
            summary=build_schema_change_summary(operations=operations),
            format_version=SCHEMA_OPERATION_FORMAT_VERSION,
            created_at=created_at,
            created_by=user_id,
            updated_at=created_at,
            updated_by=user_id,
        )
        impact = build_waiting_staged_impact(branch=branch, at=at, user_id=user_id)
        query = SchemaChangeStageQuery(
            branch_name=branch,
            schema_change_properties=self.serializer.schema_change_to_properties(record=schema_change),
            operation_properties=[
                self.serializer.operation_to_properties(
                    record=self.serializer.operation_to_record(
                        uuid=str(UUIDT()),
                        position=position,
                        operation=operation,
                        created_at=created_at,
                        created_by=user_id,
                    )
                )
                for position, operation in enumerate(operations)
            ],
            impact_properties=self.serializer.impact_to_properties(record=impact),
        )
        await self._write(query=query)
        created = query.get_data()
        if created is None:
            return None
        return StagedSchemaChange(schema_change_id=created.schema_change_id, impact_id=created.impact_id)

    async def get_staged_schema_change(self, *, branch: str) -> StagedSchemaChangeState | None:
        """Return the staged schema change of a branch with its operations in their stored order, or none.

        Raises:
            ValueError: When a stored record cannot be read, or when the positions of the operations are not 0 to the
                number of operations minus 1.

        """
        query = SchemaChangeStagedQuery(branch_name=branch)
        await query.execute(db=self.db)
        stored = query.get_data()
        if stored is None:
            return None
        schema_change = self.serializer.schema_change_from_properties(properties=stored.schema_change)
        return StagedSchemaChangeState(
            schema_change=schema_change,
            operations=self.serializer.operations_from_properties(
                schema_change_id=schema_change.uuid, properties=stored.operations
            ),
            running_apply_started_at=Timestamp(stored.running_apply_at)
            if stored.running_apply_at is not None
            else None,
        )

    async def get_staged_schema_version(self, *, branch: str, default_branch: str) -> StagedSchemaVersion:
        """Return the schema hashes that the branch and the default branch store, and the ID of its staged schema change.

        Both are read in one statement.

        Raises:
            BranchNotFoundError: When the database does not hold the branch, or the branch is being deleted.
            ValueError: When a stored schema hash cannot be read.

        """
        query = SchemaChangeStagedVersionQuery(branch_name=branch, default_branch_name=default_branch)
        await query.execute(db=self.db)
        stored = query.get_data()
        if stored is None:
            raise BranchNotFoundError(identifier=branch)
        return StagedSchemaVersion(
            schema_hash=_read_stored_schema_hash(stored.stored_schema_hash),
            default_branch_schema_hash=_read_stored_schema_hash(stored.default_branch_schema_hash),
            schema_change_id=stored.schema_change_id,
        )

    async def discard_staged_schema_change(self, *, branch: str, schema_change_id: str) -> bool:
        """Delete a schema change with its operations and its impact when it is the one staged on a branch, in one statement.

        The applications of an apply of the staged schema change are deleted too, with their steps and records.

        Returns:
            Whether the schema change was deleted. Nothing is deleted when the branch stages another schema change or
            none, or when an apply of it is running.

        """
        query = SchemaChangeStagedDiscardQuery(branch_name=branch, schema_change_id=schema_change_id)
        await self._write(query=query)
        return query.get_data()

    async def start_staged_apply(
        self,
        *,
        schema_change_id: str,
        branch: str,
        at: Timestamp,
        branch_schema_changed_at: Timestamp | None,
        user_id: str,
    ) -> StartedApply | None:
        """Create the running application of an apply of the staged schema change of a branch, with its one running step, at `at`.

        The step is linked to the schema change, which stays staged, and takes its summary.

        Args:
            schema_change_id: The staged schema change to apply.
            branch: The branch that the schema change is staged on.
            at: The time the apply starts, which the step holds until the update of the apply starts.
            branch_schema_changed_at: The time the schema of the branch last changed before the apply.
            user_id: The user who applies the schema change.

        Returns:
            The IDs of the records; None when the schema change is not stored, is not staged on the branch, or has a
            running application of an apply, and then nothing is created.

        """
        created_at = at.to_string()
        application = SchemaChangeApplication(
            uuid=str(UUIDT()),
            target_branch=branch,
            application_type=SchemaChangeApplicationType.APPLY,
            status=SchemaChangeApplicationStatus.RUNNING,
            at=created_at,
            created_at=created_at,
            created_by=user_id,
            updated_at=created_at,
            updated_by=user_id,
            branch_schema_changed_at=branch_schema_changed_at.to_string()
            if branch_schema_changed_at is not None
            else None,
        )
        step = SchemaChangeStep(
            uuid=str(UUIDT()),
            position=0,
            direction=SchemaChangeStepDirection.DIRECT,
            status=SchemaChangeStepStatus.RUNNING,
            at=created_at,
            summary="",
            source_schema_change_id=schema_change_id,
            left_out_operations=(),
            created_at=created_at,
            updated_at=created_at,
        )
        query = SchemaChangeStagedApplyStartQuery(
            schema_change_id=schema_change_id,
            branch_name=branch,
            application_properties=self.serializer.application_to_properties(record=application),
            step_properties=self.serializer.step_to_properties(record=step),
        )
        await self._write(query=query)
        if not query.get_data():
            return None
        return StartedApply(schema_change_id=schema_change_id, application_id=application.uuid, step_id=step.uuid)

    async def set_staged_apply_update_at(self, *, application_id: str, at: Timestamp) -> bool:
        """Set the timestamp of the step of the running application of an apply to `at`, the timestamp of its update.

        The application keeps the timestamp at which the apply started.

        Returns:
            Whether the timestamp was set; False when the application is not stored, or is not the running application
            of an apply of a staged schema change.

        """
        query = SchemaChangeStagedApplyUpdateStartQuery(
            application_id=application_id, at=at.to_string(), updated_at=Timestamp().to_string()
        )
        await self._write(query=query)
        return query.get_data()

    async def mark_staged_applied(
        self, *, application_id: str, version: int, parent_id: str | None, applied_at: Timestamp, user_id: str
    ) -> bool:
        """Set a staged schema change, the step of its running apply and the application to applied, and delete its impact.

        The schema change gets the version and `applied_at`, and is linked to its parent.

        Returns:
            Whether the schema change was set to applied; False when the application is not stored, is not the running
            application of an apply of a staged schema change, or when the parent is not stored.

        """
        query = SchemaChangeStagedApplyMarkAppliedQuery(
            application_id=application_id,
            version=version,
            parent_id=parent_id,
            applied_at=applied_at.to_string(),
            updated_at=Timestamp().to_string(),
            user_id=user_id,
        )
        await self._write(query=query)
        return query.get_data()

    async def mark_staged_refused(self, *, application_id: str, text: str, user_id: str) -> bool:
        """Set the running application of an apply to refused with the text, and its step to not reached.

        The schema change stays staged.

        Returns:
            Whether the application was set to refused; False when it is not stored, or is not the running
            application of an apply of a staged schema change.

        """
        return await self._end_staged_apply(
            application_id=application_id, status=SchemaChangeApplicationStatus.REFUSED, error=text, user_id=user_id
        )

    async def mark_staged_failed(self, *, application_id: str, error: str, user_id: str) -> bool:
        """Set the running application of an apply and its step to failed with the error, and close the migration records of the step.

        An applied migration record becomes rolled back, a waiting one cancelled, and a running one failed with the
        error added to its errors; a failed one stays failed. The schema change stays staged.

        Returns:
            Whether the application was set to failed; False when it is not stored, or is not the running application
            of an apply of a staged schema change.

        """
        return await self._end_staged_apply(
            application_id=application_id, status=SchemaChangeApplicationStatus.FAILED, error=error, user_id=user_id
        )

    async def mark_stopped_apply_failed(self, *, application_id: str, error: str, user_id: str) -> bool:
        """Set the running application of an apply whose worker stopped, and its step, to failed with the error.

        The migration records of the step are closed as for an apply whose update failed, and the schema change stays
        staged.

        Returns:
            Whether the application was set to failed; False when it is not stored, or is not the running application
            of an apply of a staged schema change.

        """
        return await self._end_staged_apply(
            application_id=application_id, status=SchemaChangeApplicationStatus.FAILED, error=error, user_id=user_id
        )

    async def _end_staged_apply(
        self, *, application_id: str, status: SchemaChangeApplicationStatus, error: str, user_id: str
    ) -> bool:
        query = SchemaChangeStagedApplyEndQuery(
            application_id=application_id,
            status=status,
            error=error,
            updated_at=Timestamp().to_string(),
            user_id=user_id,
        )
        await self._write(query=query)
        return query.get_data()

    async def list_running_staged_applies(self, *, branch: str | None) -> list[RunningStagedApply]:
        """Return the applies of a staged schema change whose application is running, in the order of their branch.

        Args:
            branch: The branch to read; None reads every branch.

        """
        query = SchemaChangeRunningStagedApplyListQuery(branch_name=branch)
        await query.execute(db=self.db)
        return [
            RunningStagedApply(
                branch=row.branch,
                schema_change_id=row.schema_change_id,
                application_id=row.application_id,
                step_id=row.step_id,
                started_at=Timestamp(row.started_at),
                at=Timestamp(row.at),
                branch_schema_changed_at=Timestamp(row.branch_schema_changed_at)
                if row.branch_schema_changed_at is not None
                else None,
                has_unfinished_migration=row.has_unfinished_migration,
            )
            for row in query.get_data()
        ]

    async def mark_applied(
        self,
        *,
        schema_change_id: str,
        step_id: str,
        version: int,
        parent_id: str | None,
        applied_at: Timestamp,
        user_id: str,
    ) -> bool:
        """Set a schema change, the step of its load and its application to applied, and link the schema change to its parent.

        Returns:
            Whether the schema change was set to applied; False when it, the step, its application or the parent is
            not stored, for example because its branch was deleted during the load.

        """
        query = await SchemaChangeMarkAppliedQuery.init(
            db=self.db,
            schema_change_id=schema_change_id,
            step_id=step_id,
            version=version,
            parent_id=parent_id,
            applied_at=applied_at.to_string(),
            updated_at=Timestamp().to_string(),
            user_id=user_id,
        )
        await self._write(query=query)
        return query.get_data()

    async def mark_failed(self, *, schema_change_id: str, step_id: str, error: str, user_id: str) -> bool:
        """Set a schema change, the step of its load and its application to failed, and close the migration records of the step.

        The step and the application both store the error. An applied migration record becomes rolled back, a waiting
        one cancelled, and a running one failed with the error added to its errors; a failed one stays failed.

        Returns:
            Whether the schema change was set to failed; False when it, the step or its application is not stored, for
            example because its branch was deleted during the load.

        """
        query = await SchemaChangeMarkFailedQuery.init(
            db=self.db,
            schema_change_id=schema_change_id,
            step_id=step_id,
            error=error,
            updated_at=Timestamp().to_string(),
            user_id=user_id,
        )
        await self._write(query=query)
        return query.get_data()

    async def create_migration_records(self, *, step_id: str, migrations: Sequence[SchemaUpdateMigrationInfo]) -> None:
        """Create one waiting record under a step for each migration, with the index of the migration as its position.

        The same statement links each record to the stored operation of each of its causes, among the operations of
        the schema change of the step; a cause whose operation position is not stored leaves the record without that
        link.

        Raises:
            QueryError: When the step is not stored.

        """
        if not migrations:
            return

        created_at = Timestamp().to_string()
        records = [
            SchemaChangeMigration(
                uuid=str(UUIDT()),
                position=position,
                migration_name=migration.migration_name,
                path_type=migration.path.path_type,
                schema_kind=migration.path.schema_kind,
                field_name=migration.path.field_name,
                property_name=migration.path.property_name,
                status=SchemaChangeMigrationStatus.WAITING,
                created_at=created_at,
                updated_at=created_at,
            )
            for position, migration in enumerate(migrations)
        ]
        query = await SchemaChangeMigrationCreateQuery.init(
            db=self.db,
            step_id=step_id,
            migrations=[
                self.serializer.migration_to_create_parameter(record=record, causes=migration.causes)
                for record, migration in zip(records, migrations, strict=True)
            ],
        )
        await self._write(query=query)

    async def set_migration_records_status(
        self,
        *,
        step_id: str,
        positions: Sequence[int],
        status: SchemaChangeMigrationStatus,
        nbr_migrations_executed: int | None,
        errors: Sequence[str],
    ) -> bool:
        """Set the migration records of a step at the positions given, while the step is running.

        Returns:
            Whether the step is running; False when it ended or is not stored, and then no record changes.

        """
        query = await SchemaChangeMigrationStatusUpdateQuery.init(
            db=self.db,
            step_id=step_id,
            positions=positions,
            status=status,
            nbr_migrations_executed=nbr_migrations_executed,
            errors=errors,
            updated_at=Timestamp().to_string(),
        )
        await self._write(query=query)
        return query.get_data()

    async def get_step_status(self, *, step_id: str) -> SchemaChangeStepStatus | None:
        """Return the status of a step of a schema application, or None when the step is not stored."""
        query = await SchemaChangeStepStatusQuery.init(db=self.db, step_id=step_id)
        await query.execute(db=self.db)
        return query.get_data()

    async def get_highest_applied_versions(self, *, branches: Sequence[str]) -> dict[str, int | None]:
        """Return the highest applied version of each branch, or None where none has been applied."""
        query = SchemaChangeAppliedVersionsQuery(branches=branches)
        await query.execute(db=self.db)
        return {row.branch: row.version for row in query.get_data()}

    async def get_highest_applied_version(self, *, branch: str) -> AppliedSchemaChangeVersion | None:
        query = await SchemaChangeHighestVersionQuery.init(db=self.db, branch_name=branch)
        await query.execute(db=self.db)
        highest = query.get_data()
        if highest is None:
            return None
        return AppliedSchemaChangeVersion(schema_change_id=highest.schema_change_id, version=highest.version)

    async def get_highest_applied_version_at(self, *, branch: str, at: Timestamp) -> AppliedSchemaChangeVersion | None:
        """Return the applied schema change with the highest version among those whose `applied_at` is at or before `at`."""
        query = await SchemaChangeHighestVersionAtQuery.init(
            db=self.db, branch_name=branch, applied_at_or_before=at.to_string()
        )
        await query.execute(db=self.db)
        highest = query.get_data()
        if highest is None:
            return None
        return AppliedSchemaChangeVersion(schema_change_id=highest.schema_change_id, version=highest.version)

    async def list_applied_schema_changes(
        self, *, ranges: Sequence[AppliedSchemaChangeRange]
    ) -> dict[str, AppliedSchemaChanges]:
        """Return, by branch, the applied schema changes of each range with their operations, and the highest applied versions of the branch.

        Every range is read in one query, and each branch of a range has an entry.

        Raises:
            ValueError: When two ranges name the same branch, when a stored record cannot be read, or when the positions
                of the operations of a schema change are not 0 to the number of its operations minus 1.

        """
        branches = [applied_range.branch for applied_range in ranges]
        for branch in branches:
            if branches.count(branch) > 1:
                raise ValueError(
                    f"The applied schema changes were requested with more than one range for the branch {branch}"
                )
        if not ranges:
            return {}

        query = SchemaChangeAppliedListQuery(
            ranges=[
                {
                    "branch": applied_range.branch,
                    "applied_after": applied_range.applied_after.to_string()
                    if applied_range.applied_after is not None
                    else None,
                    "applied_at_or_before": applied_range.applied_at_or_before.to_string()
                    if applied_range.applied_at_or_before is not None
                    else None,
                }
                for applied_range in ranges
            ]
        )
        await query.execute(db=self.db)
        return {
            row.branch: AppliedSchemaChanges(
                schema_changes=self._in_version_order(stored_schema_changes=row.schema_changes),
                highest_version=row.highest_version,
                highest_version_at_or_before=row.highest_version_at_or_before,
            )
            for row in query.get_data()
        }

    def _in_version_order(
        self, stored_schema_changes: Sequence[StoredSchemaChangeProperties]
    ) -> tuple[StoredSchemaChange, ...]:
        """Return the applied schema changes of one branch, in the order of their versions.

        Raises:
            ValueError: When one of them has no version or no `applied_at`.

        """
        by_version: list[tuple[int, StoredSchemaChange]] = []
        for stored in stored_schema_changes:
            schema_change = self.serializer.schema_change_from_properties(properties=stored.schema_change)
            if schema_change.version is None or schema_change.applied_at is None:
                raise ValueError(f"The applied schema change {schema_change.uuid} has no version or no `applied_at`")
            by_version.append(
                (
                    schema_change.version,
                    StoredSchemaChange(
                        schema_change_id=schema_change.uuid,
                        version=schema_change.version,
                        applied_at=Timestamp(schema_change.applied_at),
                        summary=schema_change.summary,
                        source=schema_change.source,
                        operations=self.serializer.operations_from_properties(
                            schema_change_id=schema_change.uuid, properties=stored.operations
                        ),
                    ),
                )
            )
        return tuple(schema_change for _, schema_change in sorted(by_version, key=itemgetter(0)))

    async def rewrite_applied_schema_changes(
        self, *, branch: str, schema_changes: Sequence[RebasedSchemaChange], version: int, parent_id: str | None
    ) -> None:
        """Give applied schema changes of a branch the operations, the versions and the parents that a rebase leaves them.

        A schema change that keeps an operation keeps its ID, its load and the records that its operations caused. Its
        operations are numbered from 0, its summary is built from them, and an operation that it does not keep is
        deleted. The first one takes `version` and `parent_id`, and each next one the next version and the one before
        it as its parent. A schema change that keeps no operation is deleted with its load; a step of the rebase that
        was linked to it is kept. A schema change of another branch, or one that is not applied, is left as it is.

        It runs two statements, so the caller runs it in its transaction.

        Args:
            schema_changes: Every applied schema change of the branch, in the order of their versions.

        """
        removed_ids = [
            schema_change.schema_change_id for schema_change in schema_changes if not schema_change.operations
        ]
        if removed_ids:
            await self._write(query=SchemaChangeDeleteAppliedQuery(branch_name=branch, schema_change_ids=removed_ids))
        kept = [schema_change for schema_change in schema_changes if schema_change.operations]
        if not kept:
            return

        parent_ids = [parent_id, *(schema_change.schema_change_id for schema_change in kept[:-1])]
        query = SchemaChangeRewriteQuery(
            branch_name=branch,
            schema_changes=[
                {
                    "schema_change_id": schema_change.schema_change_id,
                    "summary": build_schema_change_summary(operations=schema_change.operations),
                    "version": version + index,
                    "parent_id": schema_change_parent_id,
                    "operations": [
                        {
                            "stored_position": stored_position,
                            "properties": self._rebased_operation_properties(operation=operation, position=position),
                        }
                        for position, (operation, stored_position) in enumerate(
                            zip(schema_change.operations, schema_change.operation_positions, strict=True)
                        )
                    ],
                }
                for index, (schema_change, schema_change_parent_id) in enumerate(zip(kept, parent_ids, strict=True))
            ],
        )
        await self._write(query=query)

    def _rebased_operation_properties(self, *, operation: SchemaOperation, position: int) -> RecordProperties:
        properties = self.serializer.operation_to_properties(
            record=self.serializer.operation_to_record(
                uuid="", position=position, operation=operation, created_at="", created_by=""
            )
        )
        return {field: properties[field] for field in REBASED_OPERATION_FIELDS if field in properties}

    async def replace_with_upgrade_schema_change(
        self,
        *,
        branch: str,
        operation_groups: Sequence[Sequence[SchemaOperation]],
        version: int,
        parent_id: str | None,
        at: Timestamp,
    ) -> list[str]:
        """Delete the schema changes of a branch that are not staged, and store an applied `upgrade` schema change per group of operations.

        A group without operations stores nothing. The first one stored takes `version` and `parent_id`, and each next
        one the next version and the one before it as its parent. They have no step and no application, and are
        created and applied at `at` by the system user. The deleted schema changes go with their operations, and with
        the steps, the applications and the records of their loads, in one statement without batches, so that the
        caller can run it in its transaction. The staged schema change of the branch is kept with its operations and
        its impact.

        Returns:
            The ID of each schema change stored, in the order of the groups.

        Raises:
            QueryError: When the parent of a schema change is not stored.

        """
        await self._write(query=SchemaChangeDeleteLoadsOfBranchQuery(branch_name=branch))

        created_at = at.to_string()
        created_ids: list[str] = []
        for operations in operation_groups:
            if not operations:
                continue
            schema_change = SchemaChange(
                uuid=str(UUIDT()),
                branch=branch,
                status=SchemaChangeStatus.APPLIED,
                source=SchemaChangeSource.UPGRADE,
                summary=build_schema_change_summary(operations=operations),
                format_version=SCHEMA_OPERATION_FORMAT_VERSION,
                created_at=created_at,
                created_by=SYSTEM_USER_ID,
                updated_at=created_at,
                updated_by=SYSTEM_USER_ID,
                version=version + len(created_ids),
                applied_at=created_at,
            )
            query = SchemaChangeAppliedCreateQuery(
                schema_change_properties=self.serializer.schema_change_to_properties(record=schema_change),
                operation_properties=[
                    self.serializer.operation_to_properties(
                        record=self.serializer.operation_to_record(
                            uuid=str(UUIDT()),
                            position=position,
                            operation=operation,
                            created_at=created_at,
                            created_by=SYSTEM_USER_ID,
                        )
                    )
                    for position, operation in enumerate(operations)
                ],
                parent_id=created_ids[-1] if created_ids else parent_id,
            )
            # The queries run one at a time because they belong to the transaction of the rebase.
            await self._write(query=query)
            created_ids.append(schema_change.uuid)
        return created_ids

    async def delete_branch_schema_changes(self, *, branch: str, batch_size: int) -> int:
        """Delete the schema changes of a branch, its loads, its rebases, its merges that were not applied and its impacts.

        The schema changes that one of these applications owns are deleted with it.

        An applied merge of the branch is kept with its steps. The deletion must run outside a transaction, because it
        commits each batch of `batch_size` records on its own; a transient error runs it again, and the run deletes
        what the batches already committed did not.

        Returns:
            The number of schema changes of the branch deleted, without those that an application owned.

        """
        query = await SchemaChangeDeleteByBranchQuery.init(db=self.db, branch_name=branch, batch_size=batch_size)
        await self._write(query=query)
        return query.get_data()
