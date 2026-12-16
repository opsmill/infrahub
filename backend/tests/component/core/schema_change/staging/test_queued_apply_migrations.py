"""The migrations of an apply that wait for a task worker after the worker of the apply stopped."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, override

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.initialization import create_branch
from infrahub.core.migrations.schema.models import SchemaApplyMigrationData
from infrahub.core.migrations.schema.tasks import schema_apply_migrations
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema_change.enums import SchemaChangeEdgeType, SchemaChangeMigrationStatus
from infrahub.core.schema_change.factory import (
    build_schema_candidate_builder,
    build_schema_change_repository,
    build_staged_apply_recoverer,
)
from infrahub.core.schema_change.staging.apply_recoverer import StagedApplyRecoveryOutcome
from infrahub.core.schema_change.submitted_candidate import build_candidate_from_schemas
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import SchemaChangeStepNotRunningError
from infrahub.lock import InfrahubLockRegistry
from tests.adapters.cache import MemoryCache
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.adapters.workflow import WorkflowRecorder
from tests.component.core.merge.helpers import WorkerStoppedError
from tests.component.core.schema_change.helpers import pinned_apply_grace_period, start_apply_of_staged_schema_change
from tests.component.core.schema_change.staging.helpers import block_branch_for_an_apply
from tests.helpers.schema_change import read_schema_change_records
from tests.helpers.schema_load import NO_FIELD_CLEARS, load_schema_on_branch, store_default_branch_schema, widget_file

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.repository import StartedApply
    from infrahub.database import InfrahubDatabase
    from infrahub.events.models import EventContext
    from infrahub.workflows.constants import WorkflowPriority
    from infrahub.workflows.models import WorkflowDefinition

WIDGET_KIND = "TestingWidget"
NAME_ATTRIBUTE = {"name": "name", "kind": "Text", "unique": True}
SERIAL_ATTRIBUTE = {"name": "serial", "kind": "Text", "optional": True, "default_value": "unknown"}
NBR_WIDGETS = 2
BRANCH_NAME = "apply-with-queued-migrations"


class WorkflowThatStopsAtTheExecution(WorkflowRecorder):
    """Keeps the message of each execution, then stops the worker, as when it stops while the migrations wait for a task worker."""

    def __init__(self) -> None:
        super().__init__()
        self.messages: list[SchemaApplyMigrationData] = []

    @override
    async def execute_workflow(
        self,
        workflow: WorkflowDefinition,
        expected_return: type | None = None,
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> Any:
        message = (parameters or {})["message"]
        assert isinstance(message, SchemaApplyMigrationData)
        self.messages.append(message)
        raise WorkerStoppedError


@dataclass(frozen=True)
class QueuedApply:
    started: StartedApply
    message: SchemaApplyMigrationData
    """The message of the migration flow that no task worker started."""


async def _count_serial_attributes(db: InfrahubDatabase) -> int:
    """Return the number of widgets that hold an active serial attribute on the branch."""
    results = await db.execute_query(
        query="""
        MATCH (node:Node {kind: $kind})-[edge:HAS_ATTRIBUTE]->(:Attribute {name: $name})
        WHERE edge.branch = $branch AND edge.status = "active" AND edge.to IS NULL
        RETURN count(edge) AS nbr
        """,
        params={"kind": WIDGET_KIND, "name": SERIAL_ATTRIBUTE["name"], "branch": BRANCH_NAME},
    )
    return int(results[0].get("nbr"))


async def _migration_statuses(db: InfrahubDatabase, step_id: str) -> list[tuple[int, str]]:
    """Return the position and the status of each migration record of the step, in the order of their position."""
    records = await read_schema_change_records(db=db)
    migration_ids = records[step_id].peers(SchemaChangeEdgeType.SCHEMA_STEP_HAS_MIGRATION.value)
    return sorted(
        (int(str(records[migration_id].properties["position"])), str(records[migration_id].properties["status"]))
        for migration_id in migration_ids
    )


class TestMigrationsThatWaitForAWorker:
    """An apply whose worker stops once it submitted the migrations, before any task worker starts them.

    The tests run in order on the same apply: the read of the recovery, then the recovery and the start of the
    migrations after it.
    """

    @pytest.fixture(scope="class")
    async def queued(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> QueuedApply:
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
        await load_schema_on_branch(
            db=db, branch=default_branch_scope_class, schema=SchemaRoot(**widget_file(attributes=[NAME_ATTRIBUTE]))
        )
        for index in range(NBR_WIDGETS):
            widget = await Node.init(db=db, schema=WIDGET_KIND, branch=default_branch_scope_class)
            await widget.new(db=db, name=f"widget-{index}")
            await widget.save(db=db)
        branch = await create_branch(db=db, branch_name=BRANCH_NAME)
        branch_schema = registry.schema.get_schema_branch(name=branch.name)
        candidate = build_candidate_from_schemas(
            candidate_builder=build_schema_candidate_builder(),
            branch_schema=branch_schema,
            default_branch_schema=registry.schema.get_schema_branch(name=registry.default_branch),
            schemas=[SchemaRoot(**widget_file(attributes=[NAME_ATTRIBUTE, SERIAL_ATTRIBUTE]))],
            clears=NO_FIELD_CLEARS,
        )
        repository = build_schema_change_repository(db=db)
        staged = await repository.stage_schema_change(
            branch=branch.name, operations=candidate.operations, at=Timestamp(), user_id=SYSTEM_USER_ID
        )
        assert staged is not None
        started = await start_apply_of_staged_schema_change(
            db=db, branch=branch.name, schema_change_id=staged.schema_change_id
        )
        workflow = WorkflowThatStopsAtTheExecution()
        runner = SchemaUpdateMigrationRunner(
            executor=MigrationExecutor.WORKFLOW, record_store=repository, workflow=workflow
        )

        with pytest.raises(WorkerStoppedError):
            await runner.run(
                branch=branch,
                origin_schema=branch_schema.duplicate(),
                candidate_schema=candidate.schema,
                at=Timestamp(),
                migrations=candidate.validation.migrations,
                context=InfrahubContext.init(
                    branch=branch,
                    account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=SYSTEM_USER_ID),
                ),
                user_id=SYSTEM_USER_ID,
                step_id=started.step_id,
                node_scope=None,
                operation_ats=[],
            )

        [message] = workflow.messages
        assert message.migrations
        return QueuedApply(started=started, message=message)

    async def test_the_recovery_reads_no_running_migration(self, db: InfrahubDatabase, queued: QueuedApply) -> None:
        [apply] = await build_schema_change_repository(db=db).list_running_staged_applies(branch=BRANCH_NAME)

        assert (apply.application_id, apply.has_running_migration) == (queued.started.application_id, False)
        assert await _migration_statuses(db=db, step_id=queued.started.step_id) == [
            (position, SchemaChangeMigrationStatus.WAITING.value) for position in range(len(queued.message.migrations))
        ]

    async def test_the_recovery_recovers_the_apply_and_the_migrations_that_start_afterwards_write_nothing(
        self, db: InfrahubDatabase, queued: QueuedApply
    ) -> None:
        cache = MemoryCache()
        await block_branch_for_an_apply(db=db, cache=cache, branch_name=BRANCH_NAME, status=BranchStatus.APPLY_FAILED)
        with pinned_apply_grace_period():
            recoverer = build_staged_apply_recoverer(
                db=db,
                schema_manager=registry.schema,
                cache=cache,
                lock_registry=InfrahubLockRegistry(local_only=True),
                worker_liveness=StaticWorkerLiveness(active_worker_ids=set()),
            )

        reports = await recoverer.recover(branch_name=BRANCH_NAME, branch_names=frozenset({BRANCH_NAME}), force=False)

        assert [(report.application_id, report.outcome) for report in reports] == [
            (queued.started.application_id, StagedApplyRecoveryOutcome.RECOVERED)
        ]
        with pytest.raises(SchemaChangeStepNotRunningError, match=rf"^The step {queued.started.step_id} is no longer"):
            await schema_apply_migrations(message=queued.message)
        assert await _count_serial_attributes(db=db) == 0
        assert await _migration_statuses(db=db, step_id=queued.started.step_id) == [
            (position, SchemaChangeMigrationStatus.CANCELLED.value)
            for position in range(len(queued.message.migrations))
        ]
