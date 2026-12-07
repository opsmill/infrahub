from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from infrahub.core.merge.schema_gate import MergeSchemaGateResult
from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan, MergeSchemaSource
from infrahub.core.merge.schema_step_applier import MergeSchemaStepApplier
from infrahub.core.registry import registry
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.schema_change.replay.planner import SchemaReplayPlan

if TYPE_CHECKING:
    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.models import SchemaDiff
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.timestamp import Timestamp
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
