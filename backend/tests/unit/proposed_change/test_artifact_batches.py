from unittest.mock import AsyncMock, Mock, patch

import pytest

from infrahub.artifacts import tasks as artifact_tasks
from infrahub.artifacts.models import CheckArtifactCreate
from infrahub.core.constants import ValidatorConclusion
from infrahub.proposed_change import tasks as proposed_change_tasks
from infrahub.workflows.catalogue import GIT_REPOSITORIES_CHECK_ARTIFACT_CREATE


def make_check(target: str) -> CheckArtifactCreate:
    return CheckArtifactCreate.model_construct(
        target_id=target,
        target_name=target,
        repository_id="repository",
        branch_name="branch",
        validator_id="validator",
        artifact_name="config",
        context=Mock(),
    )


async def test_batch_dispatches_one_workflow_for_multiple_targets() -> None:
    first = make_check("first")
    second = make_check("second")
    workflow = Mock(execute_workflow=AsyncMock(return_value=ValidatorConclusion.SUCCESS))

    with patch.object(proposed_change_tasks, "get_workflow", return_value=workflow):
        outcome = await proposed_change_tasks._run_artifact_batch(client=Mock(), check_models=(first, second))

    assert outcome == ValidatorConclusion.SUCCESS
    workflow.execute_workflow.assert_awaited_once_with(
        workflow=GIT_REPOSITORIES_CHECK_ARTIFACT_CREATE,
        context=first.context,
        parameters={"model": first, "additional_models": [second]},
        expected_return=ValidatorConclusion,
    )


@pytest.mark.parametrize("target_failure", [ValidatorConclusion.FAILURE, RuntimeError("artifact failed")])
async def test_batch_keeps_rendering_after_a_target_failure(target_failure: ValidatorConclusion | Exception) -> None:
    first = make_check("first")
    second = make_check("second")
    render = AsyncMock(side_effect=[target_failure, ValidatorConclusion.SUCCESS])
    record_failure = AsyncMock()
    client = Mock()
    repositories = Mock()

    with (
        patch.object(artifact_tasks, "get_client", return_value=client),
        patch.object(artifact_tasks, "get_artifact_repositories", return_value=repositories),
        patch.object(artifact_tasks, "add_tags", new_callable=AsyncMock),
        patch.object(artifact_tasks, "get_run_logger"),
        patch.object(artifact_tasks, "_create_target", render),
        patch.object(artifact_tasks, "record_artifact_target_failure", record_failure),
    ):
        result = await artifact_tasks.create.fn(model=first, additional_models=(second,))

    assert result == ValidatorConclusion.FAILURE
    assert [call.kwargs["model"] for call in render.await_args_list] == [first, second]
    assert record_failure.await_count == int(isinstance(target_failure, Exception))


async def test_batch_without_a_result_retries_targets_individually() -> None:
    first = make_check("first")
    second = make_check("second")
    workflow = Mock(execute_workflow=AsyncMock(side_effect=RuntimeError("worker lost")))
    run_target = AsyncMock(side_effect=[ValidatorConclusion.SUCCESS, ValidatorConclusion.FAILURE])
    client = Mock()

    with (
        patch.object(proposed_change_tasks, "get_workflow", return_value=workflow),
        patch.object(proposed_change_tasks, "get_run_logger"),
        patch.object(proposed_change_tasks, "_run_artifact_target", run_target),
    ):
        result = await proposed_change_tasks._run_artifact_batch(client=client, check_models=(first, second))

    assert result == ValidatorConclusion.FAILURE
    assert [call.kwargs["check_model"] for call in run_target.await_args_list] == [first, second]
