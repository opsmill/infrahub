from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.schema.models import SchemaApplyMigrationData
from infrahub.core.migrations.schema.node_scope import BranchDiffNodesScope, MigrationNodeScope
from infrahub.core.models import SchemaUpdateMigrationInfo
from infrahub.core.path import SchemaPath
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import MigrationError
from infrahub.workflows.catalogue import SCHEMA_APPLY_MIGRATION
from tests.adapters.workflow import ExecutionRecordingWorkflow

BRANCH_NAME = "runner-branch"
USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
STEP_ID = "c81f4a26-7e59-4d03-b6a2-5f9e1d3c8b47"
MIGRATION_ERROR = "The migration node.attribute.add failed on 2 nodes"
MIGRATION_AT = "2026-03-04T05:06:07.123456Z"
EARLIER_STEP_AT = "2026-03-04T05:06:01.000000Z"


@dataclass(frozen=True)
class RunInput:
    branch: Branch
    origin_schema: SchemaBranch
    candidate_schema: SchemaBranch
    at: Timestamp
    migrations: list[SchemaUpdateMigrationInfo]
    context: InfrahubContext
    node_scope: MigrationNodeScope | None
    operation_ats: list[Timestamp]


def _build_run_input(
    node_scope: MigrationNodeScope | None = None, operation_ats: list[Timestamp] | None = None
) -> RunInput:
    return RunInput(
        branch=Branch(name=BRANCH_NAME),
        origin_schema=SchemaBranch(cache={}, name=BRANCH_NAME),
        candidate_schema=SchemaBranch(cache={}, name=BRANCH_NAME),
        at=Timestamp(MIGRATION_AT),
        migrations=[
            SchemaUpdateMigrationInfo(
                migration_name="node.attribute.add",
                path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="color"),
            )
        ],
        context=InfrahubContext(
            branch=BranchContext(name=BRANCH_NAME),
            account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=USER_ID),
        ),
        node_scope=node_scope,
        operation_ats=operation_ats or [],
    )


async def _run(
    runner: SchemaUpdateMigrationRunner, run_input: RunInput, context: InfrahubContext | None, step_id: str | None
) -> tuple[list[str], Exception | None]:
    return await runner.run(
        branch=run_input.branch,
        origin_schema=run_input.origin_schema,
        candidate_schema=run_input.candidate_schema,
        at=run_input.at,
        migrations=run_input.migrations,
        context=context,
        user_id=USER_ID,
        step_id=step_id,
        node_scope=run_input.node_scope,
        operation_ats=run_input.operation_ats,
    )


@dataclass(frozen=True)
class StepCase:
    name: str
    step_id: str | None
    node_scope: MigrationNodeScope | None
    operation_ats: list[Timestamp]


STEP_CASES: list[StepCase] = [
    StepCase(
        name="migrations_that_report_to_a_step_with_a_node_scope_and_an_earlier_timestamp",
        step_id=STEP_ID,
        node_scope=BranchDiffNodesScope(diff_branch=BRANCH_NAME),
        operation_ats=[Timestamp(EARLIER_STEP_AT)],
    ),
    StepCase(
        name="migrations_that_report_to_no_step_and_run_on_every_node",
        step_id=None,
        node_scope=None,
        operation_ats=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in STEP_CASES])
async def test_workflow_run_executes_the_migration_workflow_once_and_returns_its_errors(test_case: StepCase) -> None:
    workflow = ExecutionRecordingWorkflow()
    workflow.execute_results[SCHEMA_APPLY_MIGRATION.name] = [MIGRATION_ERROR]
    runner = SchemaUpdateMigrationRunner(executor=MigrationExecutor.WORKFLOW, workflow=workflow)
    run_input = _build_run_input(node_scope=test_case.node_scope, operation_ats=test_case.operation_ats)

    result = await _run(runner=runner, run_input=run_input, context=run_input.context, step_id=test_case.step_id)

    assert result == ([MIGRATION_ERROR], None)
    assert [call["workflow"] for call in workflow.calls] == [SCHEMA_APPLY_MIGRATION]
    assert workflow.contexts == [run_input.context]
    [call] = workflow.execute_calls
    message = call["parameters"]["message"]
    assert isinstance(message, SchemaApplyMigrationData)
    assert (
        message.branch,
        message.previous_schema,
        message.new_schema,
        message.migrations,
        message.at.to_string(),
        message.user_id,
        message.step_id,
        message.node_scope,
        message.operation_ats,
    ) == (
        run_input.branch,
        run_input.origin_schema,
        run_input.candidate_schema,
        run_input.migrations,
        MIGRATION_AT,
        USER_ID,
        test_case.step_id,
        test_case.node_scope,
        test_case.operation_ats,
    )


async def test_workflow_run_returns_the_exception_that_the_migration_workflow_raises() -> None:
    error = MigrationError(message=MIGRATION_ERROR)
    workflow = ExecutionRecordingWorkflow()
    workflow.failures.append(error)
    runner = SchemaUpdateMigrationRunner(executor=MigrationExecutor.WORKFLOW, workflow=workflow)
    run_input = _build_run_input()

    result = await _run(runner=runner, run_input=run_input, context=run_input.context, step_id=STEP_ID)

    assert result == ([], error)
    assert [call["workflow"] for call in workflow.calls] == [SCHEMA_APPLY_MIGRATION]


async def test_workflow_run_without_a_context_raises_and_executes_no_workflow() -> None:
    workflow = ExecutionRecordingWorkflow()
    runner = SchemaUpdateMigrationRunner(executor=MigrationExecutor.WORKFLOW, workflow=workflow)

    with pytest.raises(RuntimeError, match=r"^Context is required but not provided$"):
        await _run(runner=runner, run_input=_build_run_input(), context=None, step_id=STEP_ID)

    assert workflow.calls == []


def test_runner_for_workflow_migrations_cannot_be_built_without_a_workflow_service() -> None:
    with pytest.raises(RuntimeError, match=r"^Workflow service is required but not provided$"):
        SchemaUpdateMigrationRunner(executor=MigrationExecutor.WORKFLOW)


@dataclass(frozen=True)
class RequiresContextCase:
    name: str
    runner: SchemaUpdateMigrationRunner
    expected: bool


REQUIRES_CONTEXT_CASES: list[RequiresContextCase] = [
    RequiresContextCase(
        name="workflow_migrations_need_the_context_of_their_request",
        runner=SchemaUpdateMigrationRunner(executor=MigrationExecutor.WORKFLOW, workflow=ExecutionRecordingWorkflow()),
        expected=True,
    ),
    RequiresContextCase(
        name="direct_migrations_need_no_context",
        runner=SchemaUpdateMigrationRunner(executor=MigrationExecutor.DIRECT),
        expected=False,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REQUIRES_CONTEXT_CASES])
def test_only_workflow_migrations_require_a_context(test_case: RequiresContextCase) -> None:
    assert test_case.runner.requires_context is test_case.expected
