from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.tasks import delete_branch
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.registry import registry
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import ValidationError
from infrahub.workers.dependencies import build_database
from tests.component.core.rebase.helpers import build_context
from tests.helpers.branch_state import read_branch_state
from tests.helpers.component import override_worker_component
from tests.helpers.dependency_override import override_dependency
from tests.helpers.grace_period import pinned_grace_period

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder

BRANCH_NAME = "deletion-requested-before-a-rebase"

GRACE_PERIOD_SECONDS = 600
"""Longer than the test takes, so a rebase that the test starts reads as running."""


async def test_deletion_task_is_refused_and_deletes_nothing_when_a_rebase_of_the_branch_started_before_the_task(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    dependency_provider: Provider,
    memory_cache: MemoryCache,
    workflow_recorder: WorkflowRecorder,
) -> None:
    branch = await create_branch(db=db, branch_name=BRANCH_NAME)
    person = await Node.init(db=db, schema="TestPerson", branch=branch)
    await person.new(db=db, name="John", height=180)
    await person.save(db=db)
    await RebaseBranchStateStore(db=db, branch_registry=registry).start(branch=branch, at=Timestamp())
    before = await read_branch_state(db=db, branch_name=BRANCH_NAME)
    assert before.status is BranchStatus.NEED_REBASE
    edges_of_the_person = [
        edge for edge in before.edges.values() if edge.edge_type == DatabaseEdgeType.IS_PART_OF.value
    ]
    assert len(edges_of_the_person) == 1

    async with override_worker_component(db=db, cache=memory_cache, dependency_provider=dependency_provider):
        with (
            pinned_grace_period(seconds=GRACE_PERIOD_SECONDS),
            override_dependency(
                build_database,
                lambda singleton=True: db,  # noqa: ARG005
                dependency_provider=dependency_provider,
            ),
            pytest.raises(
                ValidationError,
                match=rf"^A rebase of branch '{BRANCH_NAME}' is running\. Wait until the rebase task ends, then retry\.$",
            ),
        ):
            await delete_branch(branch=BRANCH_NAME, context=build_context(default_branch=default_branch))

    assert await read_branch_state(db=db, branch_name=BRANCH_NAME) == before
    assert workflow_recorder.calls == []
