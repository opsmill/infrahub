"""A merge rollback requested before the merge ever wrote anything must leave the graph untouched."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, override

import pytest

from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.merger.exclusion_plan import MergeExclusionPlanBuilder
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.merge.application_closer import MergeApplicationCloser
from infrahub.core.merge.rollback_handler import MergeRollbackHandler, PreMergeState
from infrahub.core.merge.schema_realigner import DestinationSchemaRealigner
from infrahub.core.merge.state_restorer import MergeStateRestorer
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.node import Node
from infrahub.core.query.rollback import RollbackScope
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.dependencies.registry import get_component_registry
from tests.adapters.cache import MemoryCache
from tests.adapters.log import FakeLogger
from tests.component.core.merge.conftest import RegistrySchemaReader

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


class TestRollbackBeforeMergeIsNoop:
    @pytest.fixture(scope="class", autouse=True)
    async def _schema(
        self,
        register_core_models_schema_scope_class: SchemaBranch,
        car_person_schema_scope_class: SchemaBranch,
    ) -> None:
        return

    async def test_rollback_before_merge_is_a_noop(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
    ) -> None:
        at_existing = Timestamp()
        bystander = await Node.init(db=db, schema="TestPerson", branch=default_branch_scope_class)
        await bystander.new(db=db, name="Bystander", height=180)
        await bystander.save(db=db, at=at_existing)

        branch = await create_branch(branch_name="merge-fail-rollback", db=db)
        component_registry = get_component_registry()
        diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=branch)
        diff_merger = DiffMerger(
            db=db,
            source_branch=branch,
            destination_branch=default_branch_scope_class,
            diff_repository=diff_repository,
            exclusion_plan_builder=MergeExclusionPlanBuilder(),
            rollbacker=GraphRollbacker(db=db),
        )

        await diff_merger.revert(started_at=at_existing, step_timestamps=[])

        bystander_after = await NodeManager.get_one(db=db, id=bystander.id, branch=default_branch_scope_class)
        assert bystander_after is not None, "Rollback before any merge must not delete data at the given timestamp"
        assert bystander_after.get_attribute("name").value == "Bystander"


@dataclass(frozen=True)
class RollbackRequest:
    target_branch: str
    ats: list[str]
    scope: RollbackScope


class RecordingGraphRollbacker(GraphRollbacker):
    """A rollbacker that keeps each request, then rolls back as the real one does."""

    def __init__(self, db: InfrahubDatabase) -> None:
        super().__init__(db=db)
        self.requests: list[RollbackRequest] = []

    @override
    async def rollback(self, target_branch: Branch, ats: Sequence[Timestamp], scope: RollbackScope) -> None:
        self.requests.append(
            RollbackRequest(target_branch=target_branch.name, ats=[at.to_string() for at in ats], scope=scope)
        )
        await super().rollback(target_branch=target_branch, ats=ats, scope=scope)


class TestRollbackOfAMergeWithSteps:
    @pytest.fixture(scope="class", autouse=True)
    async def _schema(
        self,
        register_core_models_schema_scope_class: SchemaBranch,
        car_person_schema_scope_class: SchemaBranch,
    ) -> None:
        return

    async def test_rollback_covers_the_merge_timestamp_and_the_timestamp_of_each_step(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
    ) -> None:
        default_branch = default_branch_scope_class
        branch = await create_branch(branch_name="merge-with-steps-rollback", db=db)
        person = await Node.init(db=db, schema="TestPerson", branch=branch)
        await person.new(db=db, name="Merged then rolled back", height=180)
        await person.save(db=db)
        component_registry = get_component_registry()
        diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
        await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)
        rollbacker = RecordingGraphRollbacker(db=db)
        diff_merger = DiffMerger(
            db=db,
            source_branch=branch,
            destination_branch=default_branch,
            diff_repository=await component_registry.get_component(DiffRepository, db=db, branch=branch),
            exclusion_plan_builder=MergeExclusionPlanBuilder(),
            rollbacker=rollbacker,
        )
        rollback_handler = MergeRollbackHandler(
            target_branch=default_branch,
            graph_reverter=diff_merger,
            schema_manager=registry.schema,
            schema_realigner=DestinationSchemaRealigner(db=db, schema_reader=RegistrySchemaReader()),
            application_closer=MergeApplicationCloser(merge_applications=build_merge_application_repository(db=db)),
            state_restorer=MergeStateRestorer(
                db=db,
                source_branch=branch,
                merge_write_blocker=MergeWriteBlocker(cache=MemoryCache()),
                logger=FakeLogger(),
            ),
        )
        merge_at = Timestamp()
        pre_merge_state = PreMergeState(
            captured_at=merge_at,
            target_schema_changed_at=default_branch.schema_changed_at,
            source_branched_from=branch.get_branched_from(),
        )
        first_step_at = merge_at.add(microseconds=1)
        second_step_at = merge_at.add(microseconds=2)
        await diff_merger.merge_graph(at=merge_at)
        assert await NodeManager.get_one(db=db, id=person.id, branch=default_branch) is not None

        rolled_back = await rollback_handler.rollback(
            step_timestamps=[first_step_at, second_step_at],
            pre_merge_state=pre_merge_state,
            application=None,
            user_id=SYSTEM_USER_ID,
        )

        assert rolled_back is True
        assert rollbacker.requests == [
            RollbackRequest(
                target_branch=default_branch.name,
                ats=[merge_at.to_string(), first_step_at.to_string(), second_step_at.to_string()],
                scope=RollbackScope.SINCE_TIMESTAMP,
            )
        ]
        assert await NodeManager.get_one(db=db, id=person.id, branch=default_branch) is None
        await verify_graph(db=db, kinds=["TestPerson"])
