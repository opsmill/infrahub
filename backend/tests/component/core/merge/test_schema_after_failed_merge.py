from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Never, override

import pytest
from fast_depends import dependency_provider as provider

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.merge.builder import build_branch_merge_orchestrator
from infrahub.core.merge.conflict_gate import RefuseEveryConflictGate
from infrahub.core.merge.graph_merger import GraphMerger
from infrahub.core.merge.orchestrator import BranchMergeOrchestrator
from infrahub.core.merge.schema_step_applier import MergeSchemaStepApplier
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.core.schema_change.merge_application_repository import MergeApplicationRepository
from infrahub.core.schema_change.replay.step_runner import SchemaReplayStepRunner
from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner
from infrahub.database.validation import verify_graph
from infrahub.dependencies.registry import get_component_registry
from infrahub.exceptions import MergeFailedError
from infrahub.workers.dependencies import build_cache, build_component, build_database, build_event_service
from tests.adapters.cache import MemoryCache
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.workflow import HoldingWorkflowExecution
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.component import build_worker_component
from tests.helpers.dependency_override import override_dependency
from tests.helpers.workflow_override import override_workflow

from .helpers import store_default_branch_schema

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from fast_depends import Provider

    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.models import SchemaDiff, SchemaUpdateMigrationInfo, SchemaUpdateValidationResult
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.merge_application_repository import SchemaChangeCopy
    from infrahub.core.schema_change.record_serializer import SchemaChangeRecordSerializer
    from infrahub.core.schema_change.replay.step_runner import StepSchemaUpdateExecutor
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase

USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
BRANCH_NAME = "widget-color"
WIDGET_KIND = "TestingWidget"
SCHEMA_VERTEX_KINDS = ["SchemaNode", "SchemaGeneric", "SchemaAttribute", "SchemaRelationship"]
WIDGET_NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
WIDGET_COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
FAILURE_TEXT = "This merge fails on purpose"


def _widget_file(attributes: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "version": "1.0",
        "nodes": [{"name": "Widget", "namespace": "Testing", "include_in_menu": False, "attributes": attributes}],
    }


class FailurePoint:
    """Raises at one point of a merge, after reading the schema hash that the database holds for the default branch."""

    def __init__(self, db: InfrahubDatabase, default_branch_name: str) -> None:
        self.db = db
        self.default_branch_name = default_branch_name
        self.stored_hashes: list[str] = []
        """The stored schema hash of the default branch at each failure."""

    async def fail(self) -> Never:
        stored_branch = await Branch.get_by_name(db=self.db, name=self.default_branch_name)
        self.stored_hashes.append(stored_branch.active_schema_hash.main)
        raise RuntimeError(FAILURE_TEXT)


class GraphMergerFailingAfterItsWrites(GraphMerger):
    """Runs the checks and the graph merge of the merger it was built with, then fails."""

    def __init__(self, graph_merger: GraphMerger, failure_point: FailurePoint) -> None:
        self.graph_merger = graph_merger
        self.failure_point = failure_point

    @override
    async def merge(self, at: Timestamp, user_id: str = SYSTEM_USER_ID) -> MergeSchemaGateResult:
        await self.graph_merger.merge(at=at, user_id=user_id)
        await self.failure_point.fail()


class ExecutorFailingAfterTheSave:
    """Saves the schema and runs the migrations of a step with the executor it was built with, then fails."""

    def __init__(self, executor: StepSchemaUpdateExecutor, failure_point: FailurePoint) -> None:
        self.executor = executor
        self.failure_point = failure_point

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
    ) -> str:
        await self.executor.execute(
            branch=branch,
            origin_schema=origin_schema,
            rollback_schema=rollback_schema,
            candidate_schema=candidate_schema,
            at=at,
            context=context,
            diff=diff,
            migrations=migrations,
            limit=limit,
            user_id=user_id,
            manage_rollback=manage_rollback,
            step_id=step_id,
            node_scope=node_scope,
            operation_ats=operation_ats,
        )
        await self.failure_point.fail()


class FailingValidationRunner(StepValidationRunner):
    """Fails in place of the validations of the check that follows the last step of a merge."""

    def __init__(self, failure_point: FailurePoint) -> None:
        self.failure_point = failure_point

    @override
    async def run(
        self,
        *,
        branch: Branch,
        schema: SchemaBranch,
        validation: SchemaUpdateValidationResult,
        skip: frozenset[SchemaPath],
        is_isolated: bool,
    ) -> list[ValidationOutcome]:
        await self.failure_point.fail()


class RepositoryFailingAtTheCopies(MergeApplicationRepository):
    """Fails in place of the write of the schema changes of the default branch; every other write and read is stored."""

    def __init__(
        self, db: InfrahubDatabase, serializer: SchemaChangeRecordSerializer, failure_point: FailurePoint
    ) -> None:
        super().__init__(db=db, serializer=serializer)
        self.failure_point = failure_point

    @override
    async def complete_merge_application(
        self,
        *,
        application_id: str,
        default_branch: str,
        copies: Sequence[SchemaChangeCopy],
        parent_id: str | None,
        user_id: str,
    ) -> bool:
        await self.failure_point.fail()


def _orchestrator_with(
    orchestrator: BranchMergeOrchestrator,
    *,
    graph_merger: GraphMerger | None = None,
    schema_step_applier: MergeSchemaStepApplier | None = None,
) -> BranchMergeOrchestrator:
    """Return an orchestrator with the collaborators of `orchestrator`, except the ones given."""
    return BranchMergeOrchestrator(
        db=orchestrator.db,
        source_branch=orchestrator.source_branch,
        destination_branch=orchestrator.destination_branch,
        graph_merger=graph_merger or orchestrator.graph_merger,
        schema_step_applier=schema_step_applier or orchestrator.schema_step_applier,
        merge_applications=orchestrator.merge_applications,
        schema_manager=orchestrator.schema_manager,
        rollback_handler=orchestrator.rollback_handler,
        post_merge_dispatcher=orchestrator.post_merge_dispatcher,
        merge_write_blocker=orchestrator.merge_write_blocker,
        merge_start_gate=orchestrator.merge_start_gate,
        ipam_diff_parser=orchestrator.ipam_diff_parser,
        diff_repository=orchestrator.diff_repository,
        diff_serializer=orchestrator.diff_serializer,
        diff_summary_cache=orchestrator.diff_summary_cache,
        changelog_collector_factory=orchestrator.changelog_collector_factory,
    )


def _step_applier_with(
    applier: MergeSchemaStepApplier,
    *,
    step_runner: SchemaReplayStepRunner | None = None,
    validation_runner: StepValidationRunner | None = None,
    records: MergeApplicationRepository | None = None,
) -> MergeSchemaStepApplier:
    """Return a step applier with the collaborators of `applier`, except the ones given."""
    return MergeSchemaStepApplier(
        step_runner=step_runner or applier.step_runner,
        validation_runner=validation_runner or applier.validation_runner,
        records=records or applier.records,
        metadata_store=applier.metadata_store,
        version_resolver=applier.version_resolver,
        lock_registry=applier.lock_registry,
        schema_manager=applier.schema_manager,
        source_branch=applier.source_branch,
        destination_branch=applier.destination_branch,
    )


def _fail_after_the_graph_merge(
    orchestrator: BranchMergeOrchestrator, failure_point: FailurePoint
) -> BranchMergeOrchestrator:
    return _orchestrator_with(
        orchestrator,
        graph_merger=GraphMergerFailingAfterItsWrites(
            graph_merger=orchestrator.graph_merger, failure_point=failure_point
        ),
    )


def _fail_after_the_save_of_a_step(
    orchestrator: BranchMergeOrchestrator, failure_point: FailurePoint
) -> BranchMergeOrchestrator:
    step_runner = orchestrator.schema_step_applier.step_runner
    return _orchestrator_with(
        orchestrator,
        schema_step_applier=_step_applier_with(
            orchestrator.schema_step_applier,
            step_runner=SchemaReplayStepRunner(
                candidate_builder=step_runner.candidate_builder,
                executor=ExecutorFailingAfterTheSave(executor=step_runner.executor, failure_point=failure_point),
                migration_runner=step_runner.migration_runner,
                step_records=step_runner.step_records,
                schema_manager=step_runner.schema_manager,
            ),
        ),
    )


def _fail_at_the_final_check(
    orchestrator: BranchMergeOrchestrator, failure_point: FailurePoint
) -> BranchMergeOrchestrator:
    return _orchestrator_with(
        orchestrator,
        schema_step_applier=_step_applier_with(
            orchestrator.schema_step_applier, validation_runner=FailingValidationRunner(failure_point=failure_point)
        ),
    )


def _fail_at_the_write_of_the_copies(
    orchestrator: BranchMergeOrchestrator, failure_point: FailurePoint
) -> BranchMergeOrchestrator:
    return _orchestrator_with(
        orchestrator,
        schema_step_applier=_step_applier_with(
            orchestrator.schema_step_applier,
            records=RepositoryFailingAtTheCopies(
                db=orchestrator.db,
                serializer=build_merge_application_repository(db=orchestrator.db).serializer,
                failure_point=failure_point,
            ),
        ),
    )


@dataclass(frozen=True)
class FailedMergeCase:
    name: str
    fail_at: Callable[[BranchMergeOrchestrator, FailurePoint], BranchMergeOrchestrator]
    expected_error: type[Exception]
    expected_message: str
    schema_saved_before_the_failure: bool


FAILED_MERGE_CASES: list[FailedMergeCase] = [
    FailedMergeCase(
        name="graph_merge",
        fail_at=_fail_after_the_graph_merge,
        expected_error=RuntimeError,
        expected_message=FAILURE_TEXT,
        schema_saved_before_the_failure=False,
    ),
    FailedMergeCase(
        name="step_after_its_save",
        fail_at=_fail_after_the_save_of_a_step,
        expected_error=MergeFailedError,
        expected_message=(
            "Failed to merge branch 'widget-color': the schema change 'testingwidget_color_add' (version 2) "
            "failed in the save of the schema"
        ),
        schema_saved_before_the_failure=True,
    ),
    FailedMergeCase(
        name="final_check",
        fail_at=_fail_at_the_final_check,
        expected_error=MergeFailedError,
        expected_message="Failed to merge branch 'widget-color': the final check failed",
        schema_saved_before_the_failure=True,
    ),
    FailedMergeCase(
        name="write_of_the_copies",
        fail_at=_fail_at_the_write_of_the_copies,
        expected_error=MergeFailedError,
        expected_message=(
            "Failed to merge branch 'widget-color': the write of the schema changes of the default branch failed"
        ),
        schema_saved_before_the_failure=True,
    ),
]


@dataclass(frozen=True)
class BranchWithASchemaChange:
    """A default branch whose schema is stored, and a branch that added the color of the widget."""

    default_branch: Branch
    stored_hash: str
    schema_changed_at: str | None
    """The schema hash and its timestamp that the database holds for the default branch before any merge."""


class TestSchemaOfTheDefaultBranchAfterAFailedMerge:
    """After a merge that failed and was rolled back, the stored schema, its stored hash and the registry agree."""

    @pytest.fixture(scope="class")
    def dependency_provider(self) -> Provider:
        return provider

    @pytest.fixture(scope="class")
    async def branch_with_a_schema_change(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> BranchWithASchemaChange:
        default_branch = default_branch_scope_class
        await store_default_branch_schema(db=db, default_branch=default_branch)
        await load_schema_file(db=db, branch=default_branch, schema_file=_widget_file([WIDGET_NAME]))
        widget_of_the_default_branch = await Node.init(db=db, schema=WIDGET_KIND, branch=default_branch)
        await widget_of_the_default_branch.new(db=db, name="sprocket")
        await widget_of_the_default_branch.save(db=db)

        branch = await create_branch(branch_name=BRANCH_NAME, db=db)
        await load_schema_file(db=db, branch=branch, schema_file=_widget_file([WIDGET_NAME, WIDGET_COLOR]))
        widget_of_the_branch = await Node.init(db=db, schema=WIDGET_KIND, branch=branch)
        await widget_of_the_branch.new(db=db, name="gear", color="teal")
        await widget_of_the_branch.save(db=db)

        stored_default_branch = await Branch.get_by_name(db=db, name=default_branch.name)
        return BranchWithASchemaChange(
            default_branch=default_branch,
            stored_hash=stored_default_branch.active_schema_hash.main,
            schema_changed_at=stored_default_branch.schema_changed_at,
        )

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILED_MERGE_CASES])
    async def test_stored_schema_its_hash_and_the_registry_are_the_ones_from_before_the_merge(
        self,
        db: InfrahubDatabase,
        branch_with_a_schema_change: BranchWithASchemaChange,
        dependency_provider: Provider,
        case: FailedMergeCase,
    ) -> None:
        default_branch = branch_with_a_schema_change.default_branch
        hash_before = branch_with_a_schema_change.stored_hash
        failure_point = FailurePoint(db=db, default_branch_name=default_branch.name)
        source_branch = await Branch.get_by_name(db=db, name=BRANCH_NAME)
        diff_repository = await get_component_registry().get_component(DiffRepository, db=db, branch=source_branch)
        cache = MemoryCache()
        event_service = MemoryInfrahubEvent()
        component = await build_worker_component(db=db, cache=cache)
        workflow = HoldingWorkflowExecution()
        with (
            override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider),  # noqa: ARG005
            override_dependency(build_cache, lambda: cache, dependency_provider=dependency_provider),
            override_dependency(build_event_service, lambda: event_service, dependency_provider=dependency_provider),
            override_dependency(build_component, lambda: component, dependency_provider=dependency_provider),
            override_workflow(workflow, dependency_provider=dependency_provider),
            workflow.hold(),
        ):
            orchestrator = case.fail_at(
                await build_branch_merge_orchestrator(
                    db=db,
                    source_branch=source_branch,
                    destination_branch=default_branch,
                    conflict_gate=RefuseEveryConflictGate(diff_reader=diff_repository),
                ),
                failure_point,
            )
            with pytest.raises(case.expected_error, match=f"^{re.escape(case.expected_message)}$"):
                await orchestrator.merge(
                    context=InfrahubContext.init(
                        branch=default_branch, account=AccountSession(account_id=USER_ID, auth_type=AuthType.NONE)
                    )
                )

        assert len(failure_point.stored_hashes) == 1
        assert (failure_point.stored_hashes[0] != hash_before) is case.schema_saved_before_the_failure

        stored_default_branch = await Branch.get_by_name(db=db, name=default_branch.name)
        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=stored_default_branch)
        registry_schema = registry.schema.get_schema_branch(name=default_branch.name)
        assert stored_default_branch.active_schema_hash.main == hash_before
        assert stored_default_branch.schema_changed_at == branch_with_a_schema_change.schema_changed_at
        assert stored_schema.get_hash_full().main == hash_before
        assert registry_schema.get_hash_full().main == hash_before
        assert registry.branch[default_branch.name].active_schema_hash.main == hash_before
        assert default_branch.active_schema_hash.main == hash_before
        for schema in (stored_schema, registry_schema):
            widget = schema.get(name=WIDGET_KIND, duplicate=False)
            assert [attribute.name for attribute in widget.attributes if not attribute.inherited] == ["name"]

        assert (await Branch.get_by_name(db=db, name=BRANCH_NAME)).status is BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=cache).get() is None
        await verify_graph(db=db, kinds=[WIDGET_KIND, *SCHEMA_VERTEX_KINDS])
