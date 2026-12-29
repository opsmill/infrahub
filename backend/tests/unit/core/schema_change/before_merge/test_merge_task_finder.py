from __future__ import annotations

from uuid import uuid4

import pytest
from prefect.client.schemas.objects import FlowRun, StateType

from infrahub.core.schema_change.before_merge.merge_task_finder import PrefectBranchMergeTaskFinder
from infrahub.task_manager.flow_run.filters import FlowRunFilterBuilder

from .helpers import RecordingFlowRuns


@pytest.mark.parametrize("found", [True, False])
async def test_finds_running_or_cancelling_merges_tagged_with_the_source_branch(found: bool) -> None:
    run = FlowRun(flow_id=uuid4(), name="merge")
    client = RecordingFlowRuns(runs=[run] if found else [])
    finder = PrefectBranchMergeTaskFinder(client=client, filter_builder=FlowRunFilterBuilder())

    task_id = await finder.find_running(branch_name="feature")

    assert task_id == (str(run.id) if found else None)
    ((flow, runs),) = client.filters
    assert flow is not None
    assert flow.name is not None
    assert flow.name.any_ == ["branch-merge"]
    assert runs is not None
    assert runs.state is not None
    assert runs.state.type is not None
    assert runs.state.type.any_ == [StateType.RUNNING, StateType.CANCELLING]
    assert runs.tags is not None
    assert runs.tags.all_ == ["infrahub.app", "infrahub.app/branch/feature"]
