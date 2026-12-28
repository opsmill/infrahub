from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.rebase.stopped_rebase_ender import StoppedRebaseOutcome
from infrahub.core.schema import SchemaRoot
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from tests.component.core.rebase.helpers import (
    USER_ID,
    CarBranch,
    RebaseStopper,
    build_ender,
    read_hash_of_schema_in_database,
)
from tests.helpers.branch_edges import has_end_time, holds_previous_start_time, read_edges
from tests.helpers.branch_state import read_branch_state
from tests.helpers.schema.tag import TAG
from tests.helpers.schema_load import load_schema_on_branch

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder


class TestEndOfARebaseThatStoppedAfterTheBranchMoved:
    """The rebase is run by the orchestrator, and stops once the first batch of its removal of the stored start times has committed."""

    async def test_end_finishes_a_stopped_rebase_that_took_a_kind_added_on_the_default_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        branch_name = "kind-added-on-default-branch"
        await car_branch_factory(branch_name)
        await load_schema_on_branch(
            db=db, branch=default_branch_scope_class, schema=SchemaRoot(version="1.0", nodes=[TAG])
        )
        before = await read_branch_state(db=db, branch_name=branch_name)
        assert before.schema_hash is not None
        assert before.schema_hash.main != default_branch_scope_class.active_schema_hash.main
        stopper = RebaseStopper(db=db, default_branch=default_branch_scope_class, cache=memory_cache)
        await stopper.stop_during_the_removal(await Branch.get_by_name(db=db, name=branch_name))
        stopped = await Branch.get_by_name(db=db, name=branch_name)
        assert stopped.status is BranchStatus.NEED_REBASE
        assert stopped.rebase_started_at is not None
        assert Timestamp(stopped.get_branched_from()) > Timestamp(stopped.rebase_started_at)
        edges_after_stop = await read_edges(db=db, branch_name=branch_name)
        assert len([edge for edge in edges_after_stop.values() if holds_previous_start_time(edge)]) > 0
        hash_after_stop = stopped.active_schema_hash.main
        assert hash_after_stop != before.schema_hash.main

        outcome = await build_ender(db=db).end(branch=stopped, user_id=USER_ID)

        assert outcome is StoppedRebaseOutcome.FINISHED
        stored = await Branch.get_by_name(db=db, name=branch_name)
        assert stored.status is BranchStatus.OPEN
        assert stored.rebase_started_at is None
        assert stored.status_before_rebase is None
        edges = await read_edges(db=db, branch_name=branch_name)
        assert [edge for edge in edges.values() if holds_previous_start_time(edge) or has_end_time(edge)] == []
        assert stored.active_schema_hash.main == hash_after_stop
        assert stored.active_schema_hash.main == await read_hash_of_schema_in_database(db=db, branch_name=branch_name)
        assert stored.active_schema_hash.main == default_branch_scope_class.active_schema_hash.main
        await verify_graph(db=db)
