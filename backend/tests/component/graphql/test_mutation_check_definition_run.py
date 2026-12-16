from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.checks.models import CheckDefinitionRunSource, RequestCheckDefinitionRun
from infrahub.core.account import GlobalPermission, ObjectPermission
from infrahub.core.constants import GlobalPermissions, InfrahubKind, PermissionAction, PermissionDecision
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.protocols import CoreCheckInstance
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.services import InfrahubServices
from infrahub.workflows.catalogue import REQUEST_CHECK_DEFINITION_RUN
from tests.adapters.workflow import WorkflowRecorder
from tests.component.checks._branch_schema import schema_without_check_instances
from tests.helpers.graphql import graphql
from tests.helpers.permissions import define_permissions

if TYPE_CHECKING:
    from graphql import ExecutionResult

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

RUN_MUTATION = """
mutation ($id: String!, $nodes: [String!]) {
    CoreCheckDefinitionRun(data: {id: $id, nodes: $nodes}, wait_until_completion: false) {
        ok
        task { id }
    }
}
"""


def check_instance_permissions(decision: PermissionDecision) -> list[ObjectPermission]:
    return [
        ObjectPermission(namespace="Core", name="CheckInstance", action=action.value, decision=decision.value)
        for action in (PermissionAction.CREATE, PermissionAction.UPDATE)
    ]


def permission_error(decision: str) -> str:
    return (
        "You do not have one of the following permissions: "
        f"object:Core:CheckInstance:create:{decision} | object:Core:CheckInstance:update:{decision}"
    )


@pytest.fixture
async def account(db: InfrahubDatabase, register_core_models_schema: SchemaBranch) -> Node:
    obj = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await obj.new(db=db, name="ci-pipeline", account_type="Git", password="CiPipeline123")
    await obj.save(db=db)
    return obj


@pytest.fixture
async def definitions(db: InfrahubDatabase, car_person_data_generic: dict[str, Node]) -> dict[str, Node]:
    """A check definition targeted at a group of two cars, and a global check definition."""
    group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
    await group.new(db=db, name="cars", members=[car_person_data_generic["c1"], car_person_data_generic["c2"]])
    await group.save(db=db)
    targeted = await Node.init(db=db, schema=InfrahubKind.CHECKDEFINITION)
    await targeted.new(
        db=db,
        name="check_cars",
        file_path="checks/cars.py",
        class_name="CarCheck",
        repository=car_person_data_generic["r1"],
        query=car_person_data_generic["q1"],
        targets=group,
    )
    await targeted.save(db=db)
    global_check = await Node.init(db=db, schema=InfrahubKind.CHECKDEFINITION)
    await global_check.new(
        db=db,
        name="check_global",
        file_path="checks/global.py",
        class_name="GlobalCheck",
        repository=car_person_data_generic["r1"],
        query=car_person_data_generic["q1"],
    )
    await global_check.save(db=db)
    return {"targeted": targeted, "global": global_check, "group": group}


async def run_mutation(
    db: InfrahubDatabase,
    branch: Branch,
    account: Node,
    recorder: WorkflowRecorder,
    definition_id: str,
    nodes: list[str] | None = None,
) -> ExecutionResult:
    service = await InfrahubServices.new(workflow=recorder)
    session = AccountSession(authenticated=True, account_id=account.id, session_id=None, auth_type=AuthType.API)
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch, service=service, account_session=session)
    return await graphql(
        schema=gql_params.schema,
        source=RUN_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"id": definition_id, "nodes": nodes},
    )


def submitted_requests(recorder: WorkflowRecorder) -> list[Any]:
    return [call["parameters"]["model"] for call in recorder.get_submit_calls_for(REQUEST_CHECK_DEFINITION_RUN)]


async def test_run_of_named_members_on_a_branch(
    db: InfrahubDatabase,
    default_permission_backend: None,
    account: Node,
    car_person_data_generic: dict[str, Node],
    definitions: dict[str, Node],
) -> None:
    await define_permissions(
        account=account, db=db, object_permissions=check_instance_permissions(PermissionDecision.ALLOW_OTHER)
    )
    branch = await create_branch(db=db, branch_name="feat-x")
    members = [car_person_data_generic["c1"].id, car_person_data_generic["c2"].id]
    recorder = WorkflowRecorder()

    result = await run_mutation(
        db=db,
        branch=branch,
        account=account,
        recorder=recorder,
        definition_id=definitions["targeted"].id,
        nodes=members,
    )

    assert result.errors is None
    assert result.data
    assert result.data["CoreCheckDefinitionRun"]["ok"] is True
    assert result.data["CoreCheckDefinitionRun"]["task"]["id"]
    assert submitted_requests(recorder) == [
        RequestCheckDefinitionRun(
            branch="feat-x",
            check_definition_id=definitions["targeted"].id,
            repository_id=car_person_data_generic["r1"].id,
            target_members=members,
            source=CheckDefinitionRunSource.USER,
        )
    ]


async def test_definition_name_submits_the_same_request_as_its_id(
    db: InfrahubDatabase,
    default_permission_backend: None,
    account: Node,
    definitions: dict[str, Node],
) -> None:
    await define_permissions(
        account=account, db=db, object_permissions=check_instance_permissions(PermissionDecision.ALLOW_OTHER)
    )
    branch = await create_branch(db=db, branch_name="feat-x")
    by_id = WorkflowRecorder()
    by_name = WorkflowRecorder()

    id_result = await run_mutation(
        db=db, branch=branch, account=account, recorder=by_id, definition_id=definitions["targeted"].id
    )
    name_result = await run_mutation(
        db=db, branch=branch, account=account, recorder=by_name, definition_id="check_cars"
    )

    assert id_result.errors is None
    assert name_result.errors is None
    assert len(submitted_requests(by_id)) == 1
    assert submitted_requests(by_name) == submitted_requests(by_id)


@dataclass
class DefinitionCase:
    name: str
    definition_key: str | None


DEFINITION_CASES = [
    DefinitionCase(name="existing_definition", definition_key="targeted"),
    DefinitionCase(name="unknown_definition", definition_key=None),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in DEFINITION_CASES])
async def test_without_permission_nothing_runs(
    db: InfrahubDatabase,
    default_permission_backend: None,
    account: Node,
    definitions: dict[str, Node],
    case: DefinitionCase,
) -> None:
    branch = await create_branch(db=db, branch_name="feat-x")
    recorder = WorkflowRecorder()
    definition_id = definitions[case.definition_key].id if case.definition_key else "not-a-check-definition"

    result = await run_mutation(db=db, branch=branch, account=account, recorder=recorder, definition_id=definition_id)

    assert result.errors
    assert [error.message for error in result.errors] == [permission_error("allow_other")]
    assert recorder.calls == []
    assert await NodeManager.count(db=db, schema=CoreCheckInstance, branch=branch) == 0


@pytest.mark.parametrize(
    "granted",
    [pytest.param(PermissionAction.CREATE, id="create_only"), pytest.param(PermissionAction.UPDATE, id="update_only")],
)
async def test_one_of_the_two_permissions_is_not_enough(
    db: InfrahubDatabase,
    default_permission_backend: None,
    account: Node,
    definitions: dict[str, Node],
    granted: PermissionAction,
) -> None:
    await define_permissions(
        account=account,
        db=db,
        object_permissions=[
            ObjectPermission(
                namespace="Core",
                name="CheckInstance",
                action=granted.value,
                decision=PermissionDecision.ALLOW_OTHER.value,
            )
        ],
    )
    branch = await create_branch(db=db, branch_name="feat-x")
    recorder = WorkflowRecorder()

    result = await run_mutation(
        db=db, branch=branch, account=account, recorder=recorder, definition_id=definitions["targeted"].id
    )

    assert result.errors
    assert [error.message for error in result.errors] == [permission_error("allow_other")]
    assert recorder.calls == []
    assert await NodeManager.count(db=db, schema=CoreCheckInstance, branch=branch) == 0


async def test_default_branch_requires_the_permission_for_the_default_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_permission_backend: None,
    account: Node,
    definitions: dict[str, Node],
) -> None:
    await define_permissions(
        account=account,
        db=db,
        object_permissions=check_instance_permissions(PermissionDecision.ALLOW_OTHER),
        global_permissions=[
            GlobalPermission(
                action=GlobalPermissions.EDIT_DEFAULT_BRANCH.value, decision=PermissionDecision.ALLOW_ALL.value
            )
        ],
    )
    refused = WorkflowRecorder()
    refused_result = await run_mutation(
        db=db, branch=default_branch, account=account, recorder=refused, definition_id=definitions["targeted"].id
    )
    assert refused_result.errors
    assert [error.message for error in refused_result.errors] == [permission_error("allow_default")]
    assert refused.calls == []

    await define_permissions(
        account=account,
        db=db,
        object_permissions=check_instance_permissions(PermissionDecision.ALLOW_DEFAULT),
        role_name="check-runner",
        group_name="check-runners",
    )
    accepted = WorkflowRecorder()
    accepted_result = await run_mutation(
        db=db, branch=default_branch, account=account, recorder=accepted, definition_id=definitions["targeted"].id
    )
    assert accepted_result.errors is None
    assert [request.branch for request in submitted_requests(accepted)] == [default_branch.name]


async def test_unknown_definition(
    db: InfrahubDatabase,
    default_permission_backend: None,
    account: Node,
    definitions: dict[str, Node],
) -> None:
    await define_permissions(
        account=account, db=db, object_permissions=check_instance_permissions(PermissionDecision.ALLOW_OTHER)
    )
    branch = await create_branch(db=db, branch_name="feat-x")
    recorder = WorkflowRecorder()

    result = await run_mutation(
        db=db, branch=branch, account=account, recorder=recorder, definition_id="not-a-check-definition"
    )

    assert result.errors
    assert [error.message for error in result.errors] == [
        "Unable to find the node not-a-check-definition / CoreCheckDefinition in the database."
    ]
    assert recorder.calls == []


async def test_branch_that_is_not_rebased(
    db: InfrahubDatabase,
    default_permission_backend: None,
    account: Node,
    definitions: dict[str, Node],
) -> None:
    await define_permissions(
        account=account, db=db, object_permissions=check_instance_permissions(PermissionDecision.ALLOW_OTHER)
    )
    branch = await create_branch(db=db, branch_name="not-rebased")
    recorder = WorkflowRecorder()

    async with schema_without_check_instances(db=db, branch=branch):
        result = await run_mutation(
            db=db, branch=branch, account=account, recorder=recorder, definition_id=definitions["targeted"].id
        )

    assert result.errors
    assert [error.message for error in result.errors] == [
        "Rebase the branch not-rebased to run check definitions on it"
    ]
    assert recorder.calls == []


async def test_nodes_are_ignored_for_a_global_check(
    db: InfrahubDatabase,
    default_permission_backend: None,
    account: Node,
    car_person_data_generic: dict[str, Node],
    definitions: dict[str, Node],
) -> None:
    await define_permissions(
        account=account, db=db, object_permissions=check_instance_permissions(PermissionDecision.ALLOW_OTHER)
    )
    branch = await create_branch(db=db, branch_name="feat-x")
    recorder = WorkflowRecorder()

    result = await run_mutation(
        db=db,
        branch=branch,
        account=account,
        recorder=recorder,
        definition_id=definitions["global"].id,
        nodes=[car_person_data_generic["c1"].id],
    )

    assert result.errors is None
    assert submitted_requests(recorder) == [
        RequestCheckDefinitionRun(
            branch="feat-x",
            check_definition_id=definitions["global"].id,
            repository_id=car_person_data_generic["r1"].id,
            target_members=[],
            source=CheckDefinitionRunSource.USER,
        )
    ]
