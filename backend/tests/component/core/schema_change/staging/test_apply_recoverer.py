"""The recovery of the apply of a staged schema change that failed without a complete rollback, or whose worker stopped."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, override

import pytest
from infrahub_sdk.uuidt import UUIDT
from neo4j.exceptions import TransientError

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.branch.status_checker import build_branch_status_checker
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.initialization import create_branch
from infrahub.core.merge.schema_realigner import DestinationSchemaRealigner
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.update_coordinator import WorkflowMigrations
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE,
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ALREADY_ENDED_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ENDED_DURING_ROLLBACK_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_LOCK_ABSENT_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_MIGRATION_RUNNING_ERROR,
    SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY,
    SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE,
)
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationType,
    SchemaChangeEdgeType,
    SchemaChangeMigrationStatus,
)
from infrahub.core.schema_change.factory import (
    build_schema_candidate_builder,
    build_schema_change_repository,
    build_staged_apply_branch_status_writer,
    build_staged_apply_lock_reader,
    build_staged_apply_recoverer,
    build_staged_schema_change_applier,
    build_stored_branch_reader,
)
from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner, WorkflowMigrationValidator
from infrahub.core.schema_change.staging.apply_recoverer import (
    StagedApplyRecoverer,
    StagedApplyRecoveryAction,
    StagedApplyRecoveryOutcome,
    StagedApplyRecoveryReport,
)
from infrahub.core.schema_change.staging.apply_write_blocker import StagedApplyWriteBlocker
from infrahub.core.schema_change.staging.migration_counter import MigrationImpactCounter
from infrahub.core.schema_change.submitted_candidate import build_candidate_from_schemas
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.lock import GLOBAL_SCHEMA_LOCK, InfrahubLockRegistry, get_lock_cache_key
from infrahub.locks.cleaner import StaleLockCleaner
from infrahub.tasks.registry import reload_branch_registry
from tests.adapters.cache import MemoryCache
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.component.core.merge.helpers import WorkerStoppedError
from tests.component.core.schema_change.helpers import (
    STOPPED_APPLY_AGE_HOURS,
    STOPPED_APPLY_GRACE_PERIOD_SECONDS,
    pinned_apply_grace_period,
)
from tests.helpers.schema_change import (
    attribute_migration,
    read_schema_change_records,
    stated_cause,
)
from tests.helpers.schema_load import (
    NO_FIELD_CLEARS,
    build_direct_coordinator,
    load_schema_on_branch,
    store_default_branch_schema,
    widget_file,
)
from tests.unit.core.schema_change.staging.helpers import RecordingStagedApplyAnnouncer

from .helpers import (
    STOPPED_WORKER_ID,
    BranchReaderThatEndsTheApply,
    BranchReaderThatStartsAMigration,
    MigrationCounterThatStops,
    RollbackerThatEndsTheApply,
    UpdateExecutorThatStopsBeforeTheFinalStep,
    block_branch_for_an_apply,
    hold_apply_locks,
    lock_token,
    seed_stopped_apply,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.query.rollback import RollbackScope
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.application_runner import SchemaUpdateExecutor
    from infrahub.core.schema_change.protocols import BranchStateReader, MigrationCounter
    from infrahub.core.schema_change.repository import StagedSchemaChange, StartedApply
    from infrahub.database import InfrahubDatabase
    from tests.helpers.schema_change import StoredSchemaChangeRecord

WIDGET_KIND = "TestingWidget"
NAME_ATTRIBUTE = {"name": "name", "kind": "Text", "unique": True}
SERIAL_ATTRIBUTE = {"name": "serial", "kind": "Text", "optional": True, "default_value": "unknown"}
NBR_WIDGETS = 3
ACTIVE_WORKER_ID = "task-worker-active"
STOPPED_ERROR = "The worker that ran the apply stopped before the apply ended."
BRANCH_STOPPED_DURING_THE_UPDATE = "apply-stopped-during-the-update"
BRANCH_STOPPED_DURING_THE_CALCULATION = "apply-stopped-during-the-calculation"
OTHER_RUN_ERROR = "Ended by another run of the recovery."
UNREADABLE_LOCK_TOKEN = "garbled"


def _apply_lock_keys(branch_name: str) -> list[str]:
    """The keys of the locks that an apply of the branch holds until it ends."""
    return [
        get_lock_cache_key(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE),
        get_lock_cache_key(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE),
    ]


GLOBAL_SCHEMA_LOCK_KEY = get_lock_cache_key(name=GLOBAL_SCHEMA_LOCK)


@dataclass(frozen=True)
class BranchBlock:
    """The status of a branch, as the database holds it, and whether the cache holds the write block of the branch."""

    status: BranchStatus
    has_write_block: bool


async def _read_branch_block(db: InfrahubDatabase, cache: MemoryCache, branch_name: str) -> BranchBlock:
    branch = await Branch.get_by_name(db=db, name=branch_name)
    return BranchBlock(
        status=branch.status,
        has_write_block=await StagedApplyWriteBlocker(cache=cache).get(branch=branch_name) is not None,
    )


OPEN_AND_UNBLOCKED = BranchBlock(status=BranchStatus.OPEN, has_write_block=False)
APPLYING_AND_BLOCKED = BranchBlock(status=BranchStatus.APPLYING, has_write_block=True)


@dataclass(frozen=True)
class BranchState:
    """The schema hash and `schema_changed_at` of a branch, as the database holds them."""

    schema_hash: str
    schema_changed_at: str | None


async def _read_branch_state(db: InfrahubDatabase, branch_name: str) -> BranchState:
    branch = await Branch.get_by_name(db=db, name=branch_name)
    return BranchState(schema_hash=branch.active_schema_hash.main, schema_changed_at=branch.schema_changed_at)


async def _count_serial_attributes(db: InfrahubDatabase, branch_name: str) -> int:
    """Return the number of widgets that hold an active serial attribute on the branch."""
    results = await db.execute_query(
        query="""
        MATCH (node:Node {kind: $kind})-[edge:HAS_ATTRIBUTE]->(:Attribute {name: $name})
        WHERE edge.branch = $branch AND edge.status = "active" AND edge.to IS NULL
        RETURN count(edge) AS nbr
        """,
        params={"kind": WIDGET_KIND, "name": SERIAL_ATTRIBUTE["name"], "branch": branch_name},
    )
    return int(results[0].get("nbr"))


async def _stored_widget_attribute_names(db: InfrahubDatabase, branch_name: str) -> list[str]:
    branch = await Branch.get_by_name(db=db, name=branch_name)
    stored = await registry.schema.load_schema_from_db(db=db, branch=branch)
    return sorted(stored.get(name=WIDGET_KIND, duplicate=False).attribute_names)


async def _stage_serial(db: InfrahubDatabase, branch: Branch) -> StagedSchemaChange:
    """Stage the addition of the optional serial attribute, with a default value, to the widgets of the branch."""
    candidate = build_candidate_from_schemas(
        candidate_builder=build_schema_candidate_builder(),
        branch_schema=registry.schema.get_schema_branch(name=branch.name),
        default_branch_schema=registry.schema.get_schema_branch(name=registry.default_branch),
        schemas=[SchemaRoot(**widget_file(attributes=[NAME_ATTRIBUTE, SERIAL_ATTRIBUTE]))],
        clears=NO_FIELD_CLEARS,
    )
    staged = await build_schema_change_repository(db=db).stage_schema_change(
        branch=branch.name, operations=candidate.operations, at=Timestamp(), user_id=SYSTEM_USER_ID
    )
    assert staged is not None
    return staged


async def _apply_until_the_worker_stops(
    db: InfrahubDatabase,
    cache: MemoryCache,
    branch: Branch,
    staged: StagedSchemaChange,
    update_executor: SchemaUpdateExecutor,
    migration_counter: MigrationCounter,
) -> None:
    """Apply the staged schema change with the components of an apply until the worker stops, then leave its locks held by the stopped worker."""
    announcer = RecordingStagedApplyAnnouncer(journal=[])
    applier = build_staged_schema_change_applier(
        db=db,
        schema_manager=registry.schema,
        lock_registry=InfrahubLockRegistry(local_only=True),
        registry_reloader=reload_branch_registry,
        default_branch_name=registry.default_branch,
        validation_runner=StepValidationRunner(migration_validator=WorkflowMigrationValidator()),
        migration_counter=migration_counter,
        status_checker=build_branch_status_checker(db=db, cache=cache),
        update_executor=update_executor,
        announcer=announcer,
        cache=cache,
        worker_liveness=StaticWorkerLiveness(active_worker_ids={ACTIVE_WORKER_ID}),
    )
    context = InfrahubContext.init(
        branch=branch, account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=SYSTEM_USER_ID)
    )
    with pytest.raises(WorkerStoppedError):
        await applier.apply(
            branch_name=branch.name,
            schema_change_id=staged.schema_change_id,
            user_id=SYSTEM_USER_ID,
            migrations_run=WorkflowMigrations(context=context),
            task_id=str(UUIDT()),
        )
    assert announcer.announcements == []
    # The local locks of the applier were released with the stack, while those of a stopped worker stay held.
    for key in [*_apply_lock_keys(branch_name=branch.name), GLOBAL_SCHEMA_LOCK_KEY]:
        await cache.set(key=key, value=lock_token(STOPPED_WORKER_ID))


def _build_recoverer(db: InfrahubDatabase, cache: MemoryCache, grace_period_seconds: int) -> StagedApplyRecoverer:
    with pinned_apply_grace_period(seconds=grace_period_seconds):
        return build_staged_apply_recoverer(
            db=db,
            schema_manager=registry.schema,
            cache=cache,
            lock_registry=InfrahubLockRegistry(local_only=True),
            worker_liveness=StaticWorkerLiveness(active_worker_ids={ACTIVE_WORKER_ID}),
        )


def _build_recoverer_with(
    db: InfrahubDatabase,
    cache: MemoryCache,
    branch_reader: BranchStateReader | None = None,
    rollbacker: GraphRollbacker | None = None,
) -> StagedApplyRecoverer:
    """Build the recoverer of the command, with the branch reader and the rollbacker given in place of the stored ones."""
    worker_liveness = StaticWorkerLiveness(active_worker_ids={ACTIVE_WORKER_ID})
    with pinned_apply_grace_period():
        return StagedApplyRecoverer(
            db=db,
            repository=build_schema_change_repository(db=db),
            branch_reader=branch_reader or build_stored_branch_reader(db=db),
            branch_status=build_staged_apply_branch_status_writer(db=db, cache=cache),
            lock_reader=build_staged_apply_lock_reader(
                cache=cache, lock_registry=InfrahubLockRegistry(local_only=True), worker_liveness=worker_liveness
            ),
            rollbacker=rollbacker or GraphRollbacker(db=db),
            schema_realigner=DestinationSchemaRealigner(
                db=db, schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema)
            ),
            lock_cleaner=StaleLockCleaner(cache=cache, worker_liveness=worker_liveness),
            worker_liveness=worker_liveness,
        )


def _apply_ids(records: dict[str, StoredSchemaChangeRecord], schema_change_id: str) -> tuple[str, str]:
    """Return the IDs of the one application of an apply of the staged schema change, and of its step."""
    step_ids = set(records[schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_STEP.value))
    applies = [
        (uuid, step_id)
        for uuid, record in records.items()
        if record.properties.get("application_type") == SchemaChangeApplicationType.APPLY.value
        for step_id in record.peers(SchemaChangeEdgeType.SCHEMA_APPLICATION_HAS_STEP.value)
        if step_id in step_ids
    ]
    assert len(applies) == 1
    return applies[0]


async def _start_a_migration(db: InfrahubDatabase, step_id: str) -> None:
    """Give the step one migration record and set it to running, as a migration that a task worker runs does."""
    repository = build_schema_change_repository(db=db)
    await repository.create_migration_records(
        step_id=step_id, migrations=[attribute_migration(causes=[stated_cause(position=0)])]
    )
    assert await repository.set_migration_records_status(
        step_id=step_id,
        positions=[0],
        status=SchemaChangeMigrationStatus.RUNNING,
        nbr_migrations_executed=None,
        errors=[],
    )


class RollbackerThatFails(GraphRollbacker):
    """Fails any rollback, so a recovery that must not roll back proves it did not try."""

    @override
    async def rollback(self, target_branch: Branch, ats: Sequence[Timestamp], scope: RollbackScope) -> None:
        raise AssertionError(f"The writes of the branch {target_branch.name} were rolled back")


class RollbackerThatFailsOnceWithATransientError(GraphRollbacker):
    """Fails the first rollback with a transient error before it writes, then rolls back."""

    def __init__(self, db: InfrahubDatabase) -> None:
        super().__init__(db=db)
        self.nbr_calls = 0

    @override
    async def rollback(self, target_branch: Branch, ats: Sequence[Timestamp], scope: RollbackScope) -> None:
        self.nbr_calls += 1
        if self.nbr_calls == 1:
            raise TransientError("The rollback was chosen as the victim of a deadlock")
        await super().rollback(target_branch=target_branch, ats=ats, scope=scope)


@dataclass(frozen=True)
class StoppedApply:
    branch_name: str
    staged: StagedSchemaChange
    application_id: str
    step_id: str
    step_at: Timestamp
    state_before: BranchState


@dataclass(frozen=True)
class StoppedApplies:
    cache: MemoryCache
    during_the_update: StoppedApply
    during_the_calculation: StoppedApply
    records_when_stopped: dict[str, StoredSchemaChangeRecord]


class TestRecoveryOfStoppedApplies:
    """Two applies stop: one after its update saved the schema and ran the migrations, one during the calculation.

    The tests run in order on the same applies: the preview, the recovery, then a second recovery.
    """

    @pytest.fixture(scope="class")
    async def widget_ids(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> list[str]:
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
        await load_schema_on_branch(
            db=db, branch=default_branch_scope_class, schema=SchemaRoot(**widget_file(attributes=[NAME_ATTRIBUTE]))
        )
        widget_ids: list[str] = []
        for index in range(NBR_WIDGETS):
            widget = await Node.init(db=db, schema=WIDGET_KIND, branch=default_branch_scope_class)
            await widget.new(db=db, name=f"widget-{index}")
            await widget.save(db=db)
            widget_ids.append(widget.id)
        return widget_ids

    @pytest.fixture(scope="class")
    async def stopped(self, db: InfrahubDatabase, widget_ids: list[str]) -> StoppedApplies:
        cache = MemoryCache()
        applies: dict[str, StoppedApply] = {}
        for branch_name in (BRANCH_STOPPED_DURING_THE_UPDATE, BRANCH_STOPPED_DURING_THE_CALCULATION):
            branch = await create_branch(db=db, branch_name=branch_name)
            state_before = await _read_branch_state(db=db, branch_name=branch_name)
            staged = await _stage_serial(db=db, branch=branch)
            coordinator = build_direct_coordinator(db=db)
            counter = MigrationImpactCounter(database=db, concurrency=SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY)
            stops_during_the_update = branch_name == BRANCH_STOPPED_DURING_THE_UPDATE
            await _apply_until_the_worker_stops(
                db=db,
                cache=cache,
                branch=branch,
                staged=staged,
                update_executor=UpdateExecutorThatStopsBeforeTheFinalStep(executor=coordinator)
                if stops_during_the_update
                else coordinator,
                migration_counter=counter if stops_during_the_update else MigrationCounterThatStops(),
            )
            records = await read_schema_change_records(db=db)
            application_id, step_id = _apply_ids(records=records, schema_change_id=staged.schema_change_id)
            applies[branch_name] = StoppedApply(
                branch_name=branch_name,
                staged=staged,
                application_id=application_id,
                step_id=step_id,
                step_at=Timestamp(str(records[step_id].properties["at"])),
                state_before=state_before,
            )
        return StoppedApplies(
            cache=cache,
            during_the_update=applies[BRANCH_STOPPED_DURING_THE_UPDATE],
            during_the_calculation=applies[BRANCH_STOPPED_DURING_THE_CALCULATION],
            records_when_stopped=await read_schema_change_records(db=db),
        )

    def _branch_names(self, stopped: StoppedApplies) -> frozenset[str]:
        return frozenset(apply.branch_name for apply in (stopped.during_the_calculation, stopped.during_the_update))

    def _reports(self, stopped: StoppedApplies, outcome: StagedApplyRecoveryOutcome) -> list[StagedApplyRecoveryReport]:
        return [
            StagedApplyRecoveryReport(
                branch=apply.branch_name,
                action=StagedApplyRecoveryAction.ROLLBACK,
                schema_change_id=apply.staged.schema_change_id,
                application_id=apply.application_id,
                at=apply.step_at,
                outcome=outcome,
                error=None,
            )
            for apply in (stopped.during_the_calculation, stopped.during_the_update)
        ]

    async def test_preview_reports_every_stopped_apply_and_writes_nothing(
        self, db: InfrahubDatabase, stopped: StoppedApplies
    ) -> None:
        update = stopped.during_the_update
        calculation = stopped.during_the_calculation
        records = stopped.records_when_stopped
        # The update wrote at the second timestamp of the apply, and the calculation that stopped kept the first one.
        assert update.step_at > Timestamp(str(records[update.application_id].properties["at"]))
        assert calculation.step_at == Timestamp(str(records[calculation.application_id].properties["at"]))
        assert await _count_serial_attributes(db=db, branch_name=update.branch_name) == NBR_WIDGETS
        assert await _read_branch_state(db=db, branch_name=update.branch_name) != update.state_before
        for apply in (update, calculation):
            assert (
                await _read_branch_block(db=db, cache=stopped.cache, branch_name=apply.branch_name)
                == APPLYING_AND_BLOCKED
            )
        cache_before = dict(stopped.cache.storage)

        preview = await _build_recoverer(db=db, cache=stopped.cache, grace_period_seconds=0).preview(
            branch_name=None, force=False
        )

        assert preview == self._reports(stopped=stopped, outcome=StagedApplyRecoveryOutcome.RECOVERABLE)
        assert await read_schema_change_records(db=db) == records
        assert await _count_serial_attributes(db=db, branch_name=update.branch_name) == NBR_WIDGETS
        assert stopped.cache.storage == cache_before

    async def test_recovery_rolls_back_each_stopped_apply_ends_its_records_as_failed_and_reopens_its_branch(
        self, db: InfrahubDatabase, stopped: StoppedApplies
    ) -> None:
        reports = await _build_recoverer(db=db, cache=stopped.cache, grace_period_seconds=0).recover(
            branch_name=None, branch_names=self._branch_names(stopped=stopped), force=False
        )

        assert reports == self._reports(stopped=stopped, outcome=StagedApplyRecoveryOutcome.RECOVERED)
        update = stopped.during_the_update
        assert await _count_serial_attributes(db=db, branch_name=update.branch_name) == 0
        assert await _stored_widget_attribute_names(db=db, branch_name=update.branch_name) == ["name"]
        records = await read_schema_change_records(db=db)
        for apply in (update, stopped.during_the_calculation):
            assert await _read_branch_state(db=db, branch_name=apply.branch_name) == apply.state_before
            assert (
                await _read_branch_block(db=db, cache=stopped.cache, branch_name=apply.branch_name)
                == OPEN_AND_UNBLOCKED
            )
            assert (
                records[apply.application_id].properties["status"],
                records[apply.application_id].properties["error"],
                records[apply.step_id].properties["status"],
                records[apply.step_id].properties["error"],
                records[apply.staged.schema_change_id].properties["status"],
            ) == ("failed", STOPPED_ERROR, "failed", STOPPED_ERROR, "staged")
        assert {
            records[migration_id].properties["status"]
            for migration_id in records[update.step_id].peers(SchemaChangeEdgeType.SCHEMA_STEP_HAS_MIGRATION.value)
        } == {"rolled_back"}
        assert stopped.cache.storage.keys().isdisjoint(
            {
                GLOBAL_SCHEMA_LOCK_KEY,
                *_apply_lock_keys(branch_name=update.branch_name),
                *_apply_lock_keys(branch_name=stopped.during_the_calculation.branch_name),
            }
        )
        await verify_graph(db=db)

    async def test_second_recovery_reports_nothing_and_changes_nothing(
        self, db: InfrahubDatabase, stopped: StoppedApplies
    ) -> None:
        records_before = await read_schema_change_records(db=db)
        states_before = [
            await _read_branch_state(db=db, branch_name=apply.branch_name)
            for apply in (stopped.during_the_update, stopped.during_the_calculation)
        ]

        reports = await _build_recoverer(db=db, cache=stopped.cache, grace_period_seconds=0).recover(
            branch_name=None, branch_names=self._branch_names(stopped=stopped), force=True
        )

        assert reports == []
        assert await read_schema_change_records(db=db) == records_before
        assert [
            await _read_branch_state(db=db, branch_name=apply.branch_name)
            for apply in (stopped.during_the_update, stopped.during_the_calculation)
        ] == states_before


class TestRecoveryThatWaitsForAWorker:
    """Applies that started an hour ago, whose worker may still write, each on a branch of its own."""

    @pytest.fixture(scope="class")
    async def cache(self) -> MemoryCache:
        return MemoryCache()

    @pytest.fixture(scope="class")
    async def stored_schema(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> None:
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)

    def _report(
        self,
        branch_name: str,
        apply: StartedApply,
        records: dict[str, StoredSchemaChangeRecord],
        outcome: StagedApplyRecoveryOutcome,
        error: str | None,
    ) -> StagedApplyRecoveryReport:
        return StagedApplyRecoveryReport(
            branch=branch_name,
            action=StagedApplyRecoveryAction.ROLLBACK,
            schema_change_id=apply.schema_change_id,
            application_id=apply.application_id,
            at=Timestamp(str(records[apply.step_id].properties["at"])),
            outcome=outcome,
            error=error,
        )

    async def test_running_migration_refuses_an_unforced_recovery(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "apply-with-a-running-migration"
        apply = await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=STOPPED_WORKER_ID)
        await _start_a_migration(db=db, step_id=apply.step_id)
        records = await read_schema_change_records(db=db)
        recoverer = _build_recoverer(db=db, cache=cache, grace_period_seconds=STOPPED_APPLY_GRACE_PERIOD_SECONDS)

        preview = await recoverer.preview(branch_name=branch_name, force=False)
        refused = await recoverer.recover(branch_name=branch_name, branch_names=frozenset({branch_name}), force=False)

        expected_refusal = self._report(
            branch_name=branch_name,
            apply=apply,
            records=records,
            outcome=StagedApplyRecoveryOutcome.REFUSED,
            error=SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_MIGRATION_RUNNING_ERROR,
        )
        assert (preview, refused) == ([expected_refusal], [expected_refusal])
        assert await read_schema_change_records(db=db) == records
        assert await _read_branch_block(db=db, cache=cache, branch_name=branch_name) == APPLYING_AND_BLOCKED

    async def test_forced_recovery_recovers_an_apply_with_a_running_migration_and_fails_the_migration(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "forced-apply-with-a-running-migration"
        apply = await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=STOPPED_WORKER_ID)
        await _start_a_migration(db=db, step_id=apply.step_id)
        records = await read_schema_change_records(db=db)
        recoverer = _build_recoverer(db=db, cache=cache, grace_period_seconds=STOPPED_APPLY_GRACE_PERIOD_SECONDS)

        preview = await recoverer.preview(branch_name=branch_name, force=True)
        forced = await recoverer.recover(branch_name=branch_name, branch_names=frozenset({branch_name}), force=True)

        assert (preview, forced) == (
            [
                self._report(
                    branch_name=branch_name,
                    apply=apply,
                    records=records,
                    outcome=StagedApplyRecoveryOutcome.RECOVERABLE,
                    error=None,
                )
            ],
            [
                self._report(
                    branch_name=branch_name,
                    apply=apply,
                    records=records,
                    outcome=StagedApplyRecoveryOutcome.RECOVERED,
                    error=None,
                )
            ],
        )
        recovered = await read_schema_change_records(db=db)
        (migration_id,) = recovered[apply.step_id].peers(SchemaChangeEdgeType.SCHEMA_STEP_HAS_MIGRATION.value)
        assert (
            recovered[apply.application_id].properties["status"],
            recovered[apply.step_id].properties["status"],
            recovered[migration_id].properties["status"],
            recovered[migration_id].properties["errors"],
        ) == ("failed", "failed", "failed", [STOPPED_ERROR])
        assert await _read_branch_block(db=db, cache=cache, branch_name=branch_name) == OPEN_AND_UNBLOCKED

    async def test_forced_recovery_recovers_an_apply_without_a_lock_and_with_a_running_migration(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "apply-without-a-lock-and-a-running-migration"
        apply = await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=None)
        await _start_a_migration(db=db, step_id=apply.step_id)
        records = await read_schema_change_records(db=db)

        forced = await _build_recoverer(
            db=db, cache=cache, grace_period_seconds=STOPPED_APPLY_GRACE_PERIOD_SECONDS
        ).recover(branch_name=branch_name, branch_names=frozenset({branch_name}), force=True)

        assert forced == [
            self._report(
                branch_name=branch_name,
                apply=apply,
                records=records,
                outcome=StagedApplyRecoveryOutcome.RECOVERED,
                error=None,
            )
        ]

    async def test_migration_that_starts_before_the_step_fails_refuses_the_recovery(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "apply-whose-migration-starts"
        apply = await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=STOPPED_WORKER_ID)
        await build_schema_change_repository(db=db).create_migration_records(
            step_id=apply.step_id, migrations=[attribute_migration(causes=[stated_cause(position=0)])]
        )
        records = await read_schema_change_records(db=db)
        recoverer = _build_recoverer_with(
            db=db, cache=cache, branch_reader=BranchReaderThatStartsAMigration(db=db, step_id=apply.step_id)
        )

        reports = await recoverer.recover(branch_name=branch_name, branch_names=frozenset({branch_name}), force=False)

        assert reports == [
            self._report(
                branch_name=branch_name,
                apply=apply,
                records=records,
                outcome=StagedApplyRecoveryOutcome.REFUSED,
                error=SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_MIGRATION_RUNNING_ERROR,
            )
        ]
        recovered = await read_schema_change_records(db=db)
        assert (
            recovered[apply.application_id].properties["status"],
            recovered[apply.step_id].properties["status"],
        ) == ("running", "running")
        assert await _read_branch_block(db=db, cache=cache, branch_name=branch_name) == BranchBlock(
            status=BranchStatus.APPLY_FAILED, has_write_block=True
        )

    async def test_rollback_stopped_by_a_transient_error_runs_again(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "apply-whose-rollback-runs-again"
        apply = await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=STOPPED_WORKER_ID)
        records = await read_schema_change_records(db=db)
        rollbacker = RollbackerThatFailsOnceWithATransientError(db=db)

        reports = await _build_recoverer_with(db=db, cache=cache, rollbacker=rollbacker).recover(
            branch_name=branch_name, branch_names=frozenset({branch_name}), force=False
        )

        assert (reports, rollbacker.nbr_calls) == (
            [
                self._report(
                    branch_name=branch_name,
                    apply=apply,
                    records=records,
                    outcome=StagedApplyRecoveryOutcome.RECOVERED,
                    error=None,
                )
            ],
            2,
        )

    async def test_apply_without_a_lock_is_recovered_only_when_forced(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "apply-without-a-lock"
        apply = await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=None)
        records = await read_schema_change_records(db=db)
        recoverer = _build_recoverer(db=db, cache=cache, grace_period_seconds=STOPPED_APPLY_GRACE_PERIOD_SECONDS)

        preview = await recoverer.preview(branch_name=branch_name, force=False)
        refused = await recoverer.recover(branch_name=branch_name, branch_names=frozenset({branch_name}), force=False)

        expected_refusal = self._report(
            branch_name=branch_name,
            apply=apply,
            records=records,
            outcome=StagedApplyRecoveryOutcome.REFUSED,
            error=SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_LOCK_ABSENT_ERROR,
        )
        assert (preview, refused) == ([expected_refusal], [expected_refusal])
        assert await read_schema_change_records(db=db) == records

        forced = await recoverer.recover(branch_name=branch_name, branch_names=frozenset({branch_name}), force=True)

        assert forced == [
            self._report(
                branch_name=branch_name,
                apply=apply,
                records=records,
                outcome=StagedApplyRecoveryOutcome.RECOVERED,
                error=None,
            )
        ]
        await verify_graph(db=db)
        assert (await read_schema_change_records(db=db))[apply.application_id].properties["status"] == "failed"

    async def test_apply_whose_lock_an_active_worker_holds_is_not_recovered(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "apply-of-an-active-worker"
        await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=ACTIVE_WORKER_ID)
        records = await read_schema_change_records(db=db)
        cache_before = dict(cache.storage)
        recoverer = _build_recoverer(db=db, cache=cache, grace_period_seconds=STOPPED_APPLY_GRACE_PERIOD_SECONDS)

        preview = await recoverer.preview(branch_name=branch_name, force=True)
        reports = await recoverer.recover(branch_name=branch_name, branch_names=frozenset({branch_name}), force=True)

        assert (preview, reports) == ([], [])
        assert await read_schema_change_records(db=db) == records
        assert cache.storage == cache_before

    async def test_apply_whose_update_started_seconds_ago_is_recovered_once_the_grace_period_after_its_start_passed(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "apply-with-a-recent-update"
        apply = await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=STOPPED_WORKER_ID)
        repository = build_schema_change_repository(db=db)
        assert await repository.set_staged_apply_update_at(application_id=apply.application_id, at=Timestamp())
        records = await read_schema_change_records(db=db)

        reports = await _build_recoverer(
            db=db, cache=cache, grace_period_seconds=STOPPED_APPLY_GRACE_PERIOD_SECONDS
        ).recover(branch_name=branch_name, branch_names=frozenset({branch_name}), force=False)

        assert reports == [
            self._report(
                branch_name=branch_name,
                apply=apply,
                records=records,
                outcome=StagedApplyRecoveryOutcome.RECOVERED,
                error=None,
            )
        ]
        await verify_graph(db=db)

    async def test_recovery_leaves_a_stopped_apply_that_the_preview_did_not_list(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        listed_branch_name = "apply-listed-by-the-preview"
        listed = await seed_stopped_apply(
            db=db, cache=cache, branch_name=listed_branch_name, lock_holder=STOPPED_WORKER_ID
        )
        unlisted_branch_name = "apply-stopped-after-the-preview"
        unlisted = await seed_stopped_apply(
            db=db, cache=cache, branch_name=unlisted_branch_name, lock_holder=STOPPED_WORKER_ID
        )
        records = await read_schema_change_records(db=db)

        reports = await _build_recoverer(
            db=db, cache=cache, grace_period_seconds=STOPPED_APPLY_GRACE_PERIOD_SECONDS
        ).recover(branch_name=None, branch_names=frozenset({listed_branch_name}), force=False)

        assert reports == [
            self._report(
                branch_name=listed_branch_name,
                apply=listed,
                records=records,
                outcome=StagedApplyRecoveryOutcome.RECOVERED,
                error=None,
            )
        ]
        await verify_graph(db=db)
        recovered = await read_schema_change_records(db=db)
        assert (
            recovered[listed.application_id].properties["status"],
            recovered[unlisted.application_id].properties["status"],
        ) == ("failed", "running")
        assert (
            await _read_branch_block(db=db, cache=cache, branch_name=listed_branch_name),
            await _read_branch_block(db=db, cache=cache, branch_name=unlisted_branch_name),
        ) == (OPEN_AND_UNBLOCKED, APPLYING_AND_BLOCKED)

    async def test_apply_that_ended_before_its_rollback_is_refused_and_not_rolled_back(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "apply-ended-by-another-run"
        apply = await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=STOPPED_WORKER_ID)
        records = await read_schema_change_records(db=db)
        recoverer = _build_recoverer_with(
            db=db,
            cache=cache,
            branch_reader=BranchReaderThatEndsTheApply(
                db=db, application_id=apply.application_id, error=OTHER_RUN_ERROR
            ),
            rollbacker=RollbackerThatFails(db=db),
        )

        reports = await recoverer.recover(branch_name=branch_name, branch_names=frozenset({branch_name}), force=False)

        assert reports == [
            self._report(
                branch_name=branch_name,
                apply=apply,
                records=records,
                outcome=StagedApplyRecoveryOutcome.REFUSED,
                error=SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ALREADY_ENDED_ERROR,
            )
        ]
        assert (await read_schema_change_records(db=db))[apply.application_id].properties["error"] == OTHER_RUN_ERROR
        assert await _read_branch_block(db=db, cache=cache, branch_name=branch_name) == BranchBlock(
            status=BranchStatus.APPLY_FAILED, has_write_block=True
        )

    async def test_apply_that_ended_during_its_rollback_is_reported_as_failed(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "apply-ended-during-the-rollback"
        apply = await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=STOPPED_WORKER_ID)
        records = await read_schema_change_records(db=db)
        recoverer = _build_recoverer_with(
            db=db,
            cache=cache,
            rollbacker=RollbackerThatEndsTheApply(db=db, application_id=apply.application_id, error=OTHER_RUN_ERROR),
        )

        reports = await recoverer.recover(branch_name=branch_name, branch_names=frozenset({branch_name}), force=False)

        assert reports == [
            self._report(
                branch_name=branch_name,
                apply=apply,
                records=records,
                outcome=StagedApplyRecoveryOutcome.FAILED,
                error=SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ENDED_DURING_ROLLBACK_ERROR,
            )
        ]
        await verify_graph(db=db)
        assert (await read_schema_change_records(db=db))[apply.application_id].properties["error"] == OTHER_RUN_ERROR
        assert await _read_branch_block(db=db, cache=cache, branch_name=branch_name) == BranchBlock(
            status=BranchStatus.APPLY_FAILED, has_write_block=True
        )

    async def test_forced_recovery_deletes_the_locks_without_expiry_whose_token_names_no_worker(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "apply-with-unreadable-locks"
        apply = await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=None)
        impact_lock_key, apply_lock_key = _apply_lock_keys(branch_name=branch_name)
        for key in (impact_lock_key, apply_lock_key, GLOBAL_SCHEMA_LOCK_KEY):
            await cache.set(key=key, value=UNREADABLE_LOCK_TOKEN)
        records = await read_schema_change_records(db=db)

        reports = await _build_recoverer(
            db=db, cache=cache, grace_period_seconds=STOPPED_APPLY_GRACE_PERIOD_SECONDS
        ).recover(branch_name=branch_name, branch_names=frozenset({branch_name}), force=True)

        assert reports == [
            self._report(
                branch_name=branch_name,
                apply=apply,
                records=records,
                outcome=StagedApplyRecoveryOutcome.RECOVERED,
                error=None,
            )
        ]
        await verify_graph(db=db)
        assert {key: cache.storage.get(key) for key in (impact_lock_key, apply_lock_key, GLOBAL_SCHEMA_LOCK_KEY)} == {
            impact_lock_key: UNREADABLE_LOCK_TOKEN,
            apply_lock_key: None,
            GLOBAL_SCHEMA_LOCK_KEY: None,
        }

    async def test_branch_whose_apply_failed_is_recovered_without_force_when_no_worker_holds_its_lock(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "apply-whose-rollback-failed"
        apply = await seed_stopped_apply(
            db=db,
            cache=cache,
            branch_name=branch_name,
            lock_holder=None,
            branch_status=BranchStatus.APPLY_FAILED,
        )
        records = await read_schema_change_records(db=db)
        recoverer = _build_recoverer(db=db, cache=cache, grace_period_seconds=STOPPED_APPLY_GRACE_PERIOD_SECONDS)

        preview = await recoverer.preview(branch_name=branch_name, force=False)
        reports = await recoverer.recover(branch_name=branch_name, branch_names=frozenset({branch_name}), force=False)

        assert preview == [
            self._report(
                branch_name=branch_name,
                apply=apply,
                records=records,
                outcome=StagedApplyRecoveryOutcome.RECOVERABLE,
                error=None,
            )
        ]
        assert reports == [
            self._report(
                branch_name=branch_name,
                apply=apply,
                records=records,
                outcome=StagedApplyRecoveryOutcome.RECOVERED,
                error=None,
            )
        ]
        await verify_graph(db=db)
        assert (await read_schema_change_records(db=db))[apply.application_id].properties["status"] == "failed"
        assert await _read_branch_block(db=db, cache=cache, branch_name=branch_name) == OPEN_AND_UNBLOCKED

    async def test_branch_left_applying_with_no_running_application_is_reopened_and_its_locks_cleared(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "apply-stopped-before-its-application"
        await create_branch(db=db, branch_name=branch_name)
        await block_branch_for_an_apply(db=db, cache=cache, branch_name=branch_name, status=BranchStatus.APPLYING)
        await hold_apply_locks(
            cache=cache,
            branch_name=branch_name,
            worker_id=STOPPED_WORKER_ID,
            requested_at=Timestamp().subtract(hours=STOPPED_APPLY_AGE_HOURS),
        )

        reports = await _build_recoverer(
            db=db, cache=cache, grace_period_seconds=STOPPED_APPLY_GRACE_PERIOD_SECONDS
        ).recover(branch_name=branch_name, branch_names=frozenset({branch_name}), force=False)

        assert reports == [
            StagedApplyRecoveryReport(
                branch=branch_name,
                action=StagedApplyRecoveryAction.REOPEN,
                schema_change_id=None,
                application_id=None,
                at=None,
                outcome=StagedApplyRecoveryOutcome.RECOVERED,
                error=None,
            )
        ]
        assert await _read_branch_block(db=db, cache=cache, branch_name=branch_name) == OPEN_AND_UNBLOCKED
        assert cache.storage.keys().isdisjoint({GLOBAL_SCHEMA_LOCK_KEY, *_apply_lock_keys(branch_name=branch_name)})


class TestClearingOfLocksLeftWithNoRunningApplication:
    """A worker stopped while it held the locks of an apply of an open branch, with no application running."""

    @pytest.fixture(scope="class")
    async def stored_schema(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> None:
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)

    async def test_recovery_of_every_branch_finds_and_clears_the_locks_of_a_stopped_worker(
        self, db: InfrahubDatabase, stored_schema: None
    ) -> None:
        cache = MemoryCache()
        branch_name = "branch-with-locks-of-a-stopped-worker"
        live_branch_name = "branch-with-locks-of-an-active-worker"
        for name in (branch_name, live_branch_name):
            await create_branch(db=db, branch_name=name)
        requested_at = Timestamp().subtract(hours=STOPPED_APPLY_AGE_HOURS)
        await hold_apply_locks(
            cache=cache, branch_name=branch_name, worker_id=STOPPED_WORKER_ID, requested_at=requested_at
        )
        live_apply_lock_key = get_lock_cache_key(
            name=live_branch_name, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE
        )
        await cache.set(key=live_apply_lock_key, value=lock_token(ACTIVE_WORKER_ID, requested_at=requested_at))
        recoverer = _build_recoverer(db=db, cache=cache, grace_period_seconds=STOPPED_APPLY_GRACE_PERIOD_SECONDS)

        def report(outcome: StagedApplyRecoveryOutcome) -> StagedApplyRecoveryReport:
            return StagedApplyRecoveryReport(
                branch=branch_name,
                action=StagedApplyRecoveryAction.LOCK_CLEARING,
                schema_change_id=None,
                application_id=None,
                at=None,
                outcome=outcome,
                error=None,
            )

        preview = await recoverer.preview(branch_name=None, force=False)
        reports = await recoverer.recover(branch_name=None, branch_names=frozenset({branch_name}), force=False)

        assert preview == [report(outcome=StagedApplyRecoveryOutcome.RECOVERABLE)]
        assert reports == [report(outcome=StagedApplyRecoveryOutcome.RECOVERED)]
        assert sorted(cache.storage) == [live_apply_lock_key]
        assert (await Branch.get_by_name(db=db, name=branch_name)).status == BranchStatus.OPEN
