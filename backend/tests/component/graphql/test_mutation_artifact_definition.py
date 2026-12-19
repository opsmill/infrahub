from unittest.mock import call, patch

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind, MetadataOptions
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase
from infrahub.git.models import RequestArtifactDefinitionGenerate
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from infrahub.workflows.catalogue import REQUEST_ARTIFACT_DEFINITION_GENERATE
from tests.adapters.message_bus import BusRecorder
from tests.helpers.graphql import graphql


@pytest.fixture
async def group1(db: InfrahubDatabase, default_branch: Branch, car_person_data_generic: dict[str, Node]) -> Node:
    g1 = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
    await g1.new(db=db, name="group1", members=[car_person_data_generic["c1"], car_person_data_generic["c2"]])
    await g1.save(db=db)
    return g1


@pytest.fixture
async def transformation1(
    db: InfrahubDatabase, default_branch: Branch, car_person_data_generic: dict[str, Node]
) -> Node:
    t1 = await Node.init(db=db, schema="CoreTransformPython")
    await t1.new(
        db=db,
        name="transform01",
        query=str(car_person_data_generic["q1"].id),
        repository=str(car_person_data_generic["r1"].id),
        file_path="transform01.py",
        class_name="Transform01",
    )
    await t1.save(db=db)
    return t1


@pytest.fixture
async def definition1(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_data_generic: dict[str, Node],
    group1: Node,
    transformation1: Node,
) -> Node:
    ad1 = await Node.init(db=db, schema=InfrahubKind.ARTIFACTDEFINITION)
    await ad1.new(
        db=db,
        name="artifactdef01",
        targets=group1,
        transformation=transformation1,
        content_type="application/json",
        artifact_name="myartifact",
        parameters={"value": {"name": "name__value"}},
    )
    await ad1.save(db=db)
    return ad1


async def test_create_artifact_definition(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_data_generic: dict[str, Node],
    create_test_admin: Node,
    group1: Node,
    transformation1: Node,
    branch: Branch,
) -> None:
    query = """
    mutation {
        CoreArtifactDefinitionCreate(data: {
            name: { value: "Artifact 01"},
            artifact_name: { value: "myartifact"},
            parameters: { value: { name: "name__value"}},
            content_type: { value: "application/json"},
            targets: { peer: { id: "%s"} },
            transformation: { peer: { id: "%s"} },
        }) {
            ok
            object {
                id
            }
        }
    }
    """ % (
        group1.id,
        transformation1.id,
    )
    recorder = BusRecorder()
    service = await InfrahubServices.new(message_bus=recorder, workflow=WorkflowLocalExecution())

    account_session = AccountSession(
        authenticated=True, account_id=create_test_admin.id, session_id=None, auth_type=AuthType.API
    )
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch, service=service, account_session=account_session)

    with patch(
        "infrahub.services.adapters.workflow.local.WorkflowLocalExecution.submit_workflow"
    ) as mock_submit_workflow:
        result = await graphql(
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            root_value=None,
            variable_values={},
        )

        assert result.errors is None
        assert result.data
        assert result.data["CoreArtifactDefinitionCreate"]["ok"] is True
        ad_id = result.data["CoreArtifactDefinitionCreate"]["object"]["id"]

        ad1 = await NodeManager.get_one(db=db, id=ad_id, include_metadata=MetadataOptions.LINKED_NODES, branch=branch)

        assert ad1.name.value == "Artifact 01"

        context = InfrahubContext.init(
            branch=branch,
            account=account_session,
        )

        expected_calls = [
            call(
                workflow=REQUEST_ARTIFACT_DEFINITION_GENERATE,
                parameters={
                    "model": RequestArtifactDefinitionGenerate(
                        artifact_definition_id=ad1.id,
                        artifact_definition_name=ad1.name.value,
                        branch=branch.name,
                        limit=[],
                    )
                },
                context=context,
            ),
        ]
        mock_submit_workflow.assert_has_calls(expected_calls)


async def test_update_artifact_definition(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_data_generic: dict[str, Node],
    create_test_admin: Node,
    definition1: Node,
    branch: Branch,
) -> None:
    query = """
    mutation {
        CoreArtifactDefinitionUpdate(data: {
            id: "%s",
            artifact_name: { value: "myartifact2"},
        }) {
            ok
            object {
                id
            }
        }
    }
    """ % (definition1.id)

    recorder = BusRecorder()
    service = await InfrahubServices.new(message_bus=recorder, workflow=WorkflowLocalExecution())
    account_session = AccountSession(
        authenticated=True, account_id=create_test_admin.id, session_id=None, auth_type=AuthType.API
    )
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch, service=service, account_session=account_session)
    with patch(
        "infrahub.services.adapters.workflow.local.WorkflowLocalExecution.submit_workflow"
    ) as mock_submit_workflow:
        result = await graphql(
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            root_value=None,
            variable_values={},
        )

        assert result.errors is None
        assert result.data
        assert result.data["CoreArtifactDefinitionUpdate"]["ok"] is True

        ad1_post = await NodeManager.get_one(
            db=db, id=definition1.id, include_metadata=MetadataOptions.LINKED_NODES, branch=branch
        )

        assert ad1_post.artifact_name.value == "myartifact2"

        context = InfrahubContext.init(
            branch=branch,
            account=account_session,
        )

        expected_calls = [
            call(
                workflow=REQUEST_ARTIFACT_DEFINITION_GENERATE,
                parameters={
                    "model": RequestArtifactDefinitionGenerate(
                        artifact_definition_id=definition1.id,
                        artifact_definition_name=definition1.name.value,
                        branch=branch.name,
                        limit=[],
                    )
                },
                context=context,
            ),
        ]
        mock_submit_workflow.assert_has_calls(expected_calls)
