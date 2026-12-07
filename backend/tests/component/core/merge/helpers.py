from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.merge.builder import build_branch_merge_orchestrator
from infrahub.core.merge.conflict_gate import RefuseEveryConflictGate
from infrahub.core.merge.schema_gate import MergeSchemaGateResult
from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan, MergeSchemaSource
from infrahub.core.merge.schema_step_applier import MergeSchemaStepApplier
from infrahub.core.query.rollback import RollbackScope
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.schema_change.replay.planner import SchemaReplayPlan
from infrahub.core.timestamp import Timestamp
from infrahub.dependencies.registry import get_component_registry
from infrahub.workers.dependencies import build_cache, build_component, build_database, build_event_service
from tests.adapters.cache import MemoryCache
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.workflow import HoldingWorkflowExecution
from tests.helpers.component import build_worker_component
from tests.helpers.dependency_override import override_dependency
from tests.helpers.workflow_override import override_workflow

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.models import SchemaDiff
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


@dataclass(frozen=True)
class SchemaDatabaseLoad:
    branch: str
    at: str


class CountingMergeSchemaSource(MergeSchemaSource):
    """A schema source that keeps each read of a schema from the database, and reads through a schema manager."""

    def __init__(self, schema_manager: SchemaManager) -> None:
        self.schema_manager = schema_manager
        self.database_loads: list[SchemaDatabaseLoad] = []

    @override
    def get_schema_branch(self, *, name: str) -> SchemaBranch:
        return self.schema_manager.get_schema_branch(name=name)

    @override
    async def load_schema_from_db(self, *, db: InfrahubDatabase, branch: Branch, at: Timestamp) -> SchemaBranch:
        self.database_loads.append(SchemaDatabaseLoad(branch=branch.name, at=at.to_string()))
        return await self.schema_manager.load_schema_from_db(db=db, branch=branch, at=at)


def gate_result_without_a_step(
    *, source_branch: Branch, destination_branch: Branch, application_id: str | None
) -> MergeSchemaGateResult:
    """Return what the checks before a merge return for a plan with no step, with the application that they stored."""
    return MergeSchemaGateResult(
        plan=MergeSchemaPlan(
            plan=SchemaReplayPlan(
                default_on_branch=(),
                branch_on_default=(),
                final_schema=registry.schema.get_schema_branch(name=destination_branch.name),
            ),
            resolutions=SchemaConflictResolutions(),
            ancestor_schema=None,
            branch_version=None,
            default_branch_version=None,
            branched_from=source_branch.get_branched_from(),
        ),
        application_id=application_id,
        step_ids=(),
    )


@dataclass(frozen=True)
class SchemaStepApplication:
    gate_result: MergeSchemaGateResult
    merge_at: Timestamp
    user_id: str


class FixedMergeSchemaStepApplier(MergeSchemaStepApplier):
    """Returns the schema difference it was built with, or raises `error`, and keeps each request; it runs no step."""

    def __init__(self, schema_diff: SchemaDiff | None = None, error: BaseException | None = None) -> None:
        self.schema_diff = schema_diff
        self.error = error
        self.applications: list[SchemaStepApplication] = []

    @override
    async def apply(
        self, *, gate_result: MergeSchemaGateResult, merge_at: Timestamp, context: InfrahubContext, user_id: str
    ) -> SchemaDiff | None:
        self.applications.append(SchemaStepApplication(gate_result=gate_result, merge_at=merge_at, user_id=user_id))
        if self.error is not None:
            raise self.error
        return self.schema_diff


@dataclass(frozen=True)
class CompletedMerge:
    """The timestamps at which a merge that completed wrote to the graph."""

    merge_at: Timestamp
    step_timestamps: tuple[Timestamp, ...]
    """The timestamp of each step of the merge, in the order of the steps."""


async def store_default_branch_schema(*, db: InfrahubDatabase, default_branch: Branch) -> None:
    """Write the schema that the registry holds for the default branch to the database, then register it as stored.

    A merge of a branch with schema changes reads the schema that the default branch had when the branch was
    created from the database.
    """
    await registry.schema.load_schema_to_db(
        schema=registry.schema.get_schema_branch(name=default_branch.name), branch=default_branch, db=db, at=Timestamp()
    )
    registry.schema.set_schema_branch(
        name=default_branch.name, schema=await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    )
    default_branch.update_schema_hash()
    await default_branch.save(db=db)


async def merge_with_the_components_of_a_merge(
    *, db: InfrahubDatabase, branch: Branch, default_branch: Branch, dependency_provider: Provider, user_id: str
) -> CompletedMerge:
    """Merge a branch into the default branch with the components that a merge is built with.

    The merge refuses every conflict. The workflows that it submits are held and none of them runs.

    Raises:
        ValueError: When the merge stored no application, as for a branch with no schema change.

    """
    diff_repository = await get_component_registry().get_component(DiffRepository, db=db, branch=branch)
    cache = MemoryCache()
    event_service = MemoryInfrahubEvent()
    component = await build_worker_component(db=db, cache=cache)
    workflow = HoldingWorkflowExecution()
    source_branch = await Branch.get_by_name(db=db, name=branch.name)
    with (
        override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider),  # noqa: ARG005
        override_dependency(build_cache, lambda: cache, dependency_provider=dependency_provider),
        override_dependency(build_event_service, lambda: event_service, dependency_provider=dependency_provider),
        override_dependency(build_component, lambda: component, dependency_provider=dependency_provider),
        override_workflow(workflow, dependency_provider=dependency_provider),
        workflow.hold(),
    ):
        orchestrator = await build_branch_merge_orchestrator(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch,
            conflict_gate=RefuseEveryConflictGate(diff_reader=diff_repository),
        )
        await orchestrator.merge(
            context=InfrahubContext.init(
                branch=default_branch, account=AccountSession(account_id=user_id, auth_type=AuthType.NONE)
            )
        )
    application = await build_merge_application_repository(db=db).get_latest_merge_application(
        source_branch=branch.name
    )
    if application is None:
        raise ValueError(f"The merge of the branch {branch.name} stored no application")
    return CompletedMerge(merge_at=Timestamp(application.application.at), step_timestamps=application.step_timestamps)


async def roll_back_completed_merge(*, db: InfrahubDatabase, default_branch: Branch, merge: CompletedMerge) -> None:
    """Reverse the writes of a merge on the default branch, at its timestamp and at the timestamp of each of its steps."""
    await GraphRollbacker(db=db).rollback(
        target_branch=default_branch,
        ats=[merge.merge_at, *merge.step_timestamps],
        scope=RollbackScope.SINCE_TIMESTAMP,
    )
