from collections.abc import AsyncGenerator, Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from graphql import ExecutionResult
from infrahub_sdk.graphql import Query
from prefect.artifacts import ArtifactRequest
from prefect.client.orchestration import PrefectClient, get_client
from prefect.client.schemas.actions import DeploymentScheduleCreate
from prefect.client.schemas.schedules import CronSchedule
from prefect.flows import FlowRun
from prefect.states import Cancelled, Completed, Failed, Scheduled, State

from infrahub.artifacts.tasks import create as check_artifact_target
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.node import Node
from infrahub.database import InfrahubDatabase
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.proposed_change.tasks import validate_artifacts_generation
from infrahub.services import InfrahubServices
from infrahub.tasks.dummy import dummy_flow, dummy_flow_broken
from infrahub.webhook.tasks.process import webhook_send
from infrahub.workers.dependencies import build_cache, clear_singletons
from infrahub.workflows.catalogue import CLEAN_UP_DEADLOCKS
from infrahub.workflows.constants import TAG_NAMESPACE, WorkflowTag, WorkflowType
from tests.helpers.graphql import graphql

QUERY_TASK = """
query TaskQuery(
    $related_nodes: [String]
) {
  InfrahubTask(related_node__ids: $related_nodes) {
    count
    edges {
      node {
        conclusion
        created_at
        id
        state
        progress
        branch
        tags
        workflow
        parameters
        related_node
        related_node_kind
        related_nodes {
            id
            kind
        }
        title
        updated_at
        start_time
      }
    }
  }
}
"""

QUERY_TASK_WITH_LOGS = """
query TaskQuery(
    $related_nodes: [String]
) {
  InfrahubTask(related_node__ids: $related_nodes) {
    count
    edges {
      node {
        conclusion
        created_at
        id
        related_node
        related_node_kind
        related_nodes {
            id
            kind
        }
        title
        updated_at
        logs {
            edges {
                node {
                    id
                    message
                    severity
                    timestamp
                }
            }
        }
      }
    }
  }
}
"""


QUERY_TASK_WITH_LOG_OFFSET = """
query TaskQuery(
    $related_nodes: [String]
) {
  InfrahubTask(related_node__ids: $related_nodes, log_offset: 1, log_limit: 10) {
    count
    edges {
      node {
        conclusion
        created_at
        id
        related_node
        related_node_kind
        related_nodes {
            id
            kind
        }
        title
        updated_at
        logs {
            edges {
                node {
                    id
                    message
                    severity
                    timestamp
                }
            }
        }
      }
    }
  }
}
"""


QUERY_TASK_TYPED = """
query TaskQuery {
  InfrahubTask {
    count
    edges {
      node {
        __typename
        id
        title
        workflow
        available_actions {
            action
            available
            unavailability_reason
        }
        error {
            status_class
            message
            remediation
        }
        ... on WebhookDeliveryTask {
            http_request {
                url
                headers
            }
            http_response {
                status_code
                body
                latency_ms
            }
        }
      }
    }
  }
}
"""


@pytest.fixture(autouse=True)
def cache_singleton_with_redis_settings(redis: dict[int, int] | None) -> Generator[None]:
    """The task queries read flow-run counts through the cache singleton that the service of each query holds.

    Depending on which modules ran earlier in this process, that singleton may have been
    built while the redis settings of this module were not applied yet, pointing it at a
    cache that does not exist. Drop it so it is rebuilt against the active settings, and
    drop it again afterwards so later modules do not inherit it.
    """
    clear_singletons()
    yield
    clear_singletons()


@pytest.fixture
async def tag_blue(db: InfrahubDatabase, default_branch: Branch) -> Node:
    blue = await Node.init(db=db, schema=InfrahubKind.TAG, branch=default_branch)
    await blue.new(db=db, name="Blue", description="The Blue tag")
    await blue.save(db=db)
    return blue


@pytest.fixture
async def tag_red(db: InfrahubDatabase, default_branch: Branch) -> Node:
    blue = await Node.init(db=db, schema=InfrahubKind.TAG, branch=default_branch)
    await blue.new(db=db, name="Red", description="The REd tag")
    await blue.save(db=db)
    return blue


@pytest.fixture
async def prefect_client(prefect_test_fixture: Generator[None]) -> AsyncGenerator[PrefectClient]:
    async with get_client(sync_client=False) as client:
        yield client


@pytest.fixture
async def delete_flow_runs(prefect_client: PrefectClient) -> None:
    flows = await prefect_client.read_flow_runs()
    for flow in flows:
        await prefect_client.delete_flow_run(flow_run_id=flow.id)


@pytest.fixture
async def flow_runs_data(
    prefect_client: PrefectClient, tag_blue: Node, tag_red: Node, account_bob: Node
) -> dict[str, FlowRun]:
    branch1_tag = WorkflowTag.BRANCH.render(identifier="branch1")
    db_tag = WorkflowTag.DATABASE_CHANGE.render()
    items = [
        await prefect_client.create_flow_run(
            flow=dummy_flow,
            name="dummy-completed-br1-db",
            parameters={"firstname": "john", "lastname": "doe"},
            tags=[TAG_NAMESPACE, branch1_tag, db_tag],
            state=State(type="COMPLETED"),
        ),
        await prefect_client.create_flow_run(
            flow=dummy_flow_broken,
            name="dummy-completed-no-tag",
            parameters={"firstname": "jane", "lastname": "doe"},
            tags=[],
            state=State(type="COMPLETED"),
        ),
        await prefect_client.create_flow_run(
            flow=dummy_flow,
            name="dummy-completed-no-branch",
            parameters={"firstname": "jane", "lastname": "doe"},
            tags=[TAG_NAMESPACE],
            state=State(type="COMPLETED"),
        ),
        await prefect_client.create_flow_run(
            flow=dummy_flow_broken,
            name="dummy-scheduled-no-tag",
            parameters={"firstname": "jane", "lastname": "doe"},
            tags=[],
            state=State(type="SCHEDULED"),
        ),
        await prefect_client.create_flow_run(
            flow=dummy_flow,
            name="dummy-scheduled-blue-db",
            parameters={"firstname": "xxxx", "lastname": "yyy"},
            tags=[TAG_NAMESPACE, WorkflowTag.RELATED_NODE.render(identifier=tag_blue.get_id()), db_tag],
            state=State(type="SCHEDULED"),
        ),
        await prefect_client.create_flow_run(
            flow=dummy_flow_broken,
            name="dummy-completed-account-br1-db",
            parameters={"firstname": "xxxx", "lastname": "zzzzz"},
            tags=[
                TAG_NAMESPACE,
                WorkflowTag.RELATED_NODE.render(identifier=account_bob.get_id()),
                WorkflowTag.RELATED_NODE.render(identifier=tag_red.get_id()),
                branch1_tag,
                db_tag,
            ],
            state=State(type="COMPLETED"),
        ),
        await prefect_client.create_flow_run(
            flow=dummy_flow,
            name="dummy-scheduled-br1-db",
            parameters={"firstname": "xxxx", "lastname": "yyy"},
            tags=[TAG_NAMESPACE, branch1_tag, db_tag],
            state=State(type="SCHEDULED"),
        ),
        await prefect_client.create_flow_run(
            flow=dummy_flow_broken,
            name="dummy-running-br1-db",
            parameters={"firstname": "xxxx", "lastname": "yyy"},
            tags=[TAG_NAMESPACE, branch1_tag, db_tag],
            state=State(type="RUNNING"),
        ),
        await prefect_client.create_flow_run(
            flow=dummy_flow,
            name="dummy-running-br1",
            parameters={"firstname": "xxxx", "lastname": "yyy"},
            tags=[TAG_NAMESPACE, branch1_tag],
            state=State(type="RUNNING"),
        ),
    ]

    return {item.name: item for item in items}


async def run_query(db: InfrahubDatabase, branch: Branch, query: str, variables: dict[str, Any]) -> ExecutionResult:
    branch.update_schema_hash()
    service = await InfrahubServices.new(cache=await build_cache())
    gql_params = await prepare_graphql_params(db=db, branch=branch, service=service)
    return await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values=variables,
    )


async def test_task_query_prefect(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    delete_flow_runs: None,
    flow_runs_data: dict[str, FlowRun],
) -> None:
    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY_TASK_WITH_LOGS,
        variables={},
    )
    assert result.errors is None
    assert result.data

    task_names = sorted([task["node"]["title"] for task in result.data["InfrahubTask"]["edges"]])
    assert task_names == [
        "dummy-completed-account-br1-db",
        "dummy-completed-br1-db",
        "dummy-completed-no-branch",
        "dummy-running-br1",
        "dummy-running-br1-db",
        "dummy-scheduled-blue-db",
        "dummy-scheduled-br1-db",
    ]
    assert result.data["InfrahubTask"]["count"] == len(task_names)


async def test_task_query_filter_workflow(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    delete_flow_runs: None,
    flow_runs_data: dict[str, FlowRun],
) -> None:
    QUERY = """
    query {
        InfrahubTask(workflow: ["dummy-flow"]) {
            count
            edges {
                node {
                    id
                    title
                }
            }
        }
    }
    """

    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY,
        variables={},
    )
    assert result.errors is None
    assert result.data

    task_names = sorted([task["node"]["title"] for task in result.data["InfrahubTask"]["edges"]])
    assert task_names == [
        "dummy-completed-br1-db",
        "dummy-completed-no-branch",
        "dummy-running-br1",
        "dummy-scheduled-blue-db",
        "dummy-scheduled-br1-db",
    ]
    assert result.data["InfrahubTask"]["count"] == len(task_names)


async def test_task_query_filter_workflow_state(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    delete_flow_runs: None,
    flow_runs_data: dict[str, FlowRun],
) -> None:
    QUERY = """
    query {
        InfrahubTask(workflow: ["dummy-flow"], state: [RUNNING, SCHEDULED]) {
            count
            edges {
                node {
                    id
                    title
                }
            }
        }
    }
    """

    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY,
        variables={},
    )
    assert result.errors is None
    assert result.data

    task_names = sorted([task["node"]["title"] for task in result.data["InfrahubTask"]["edges"]])
    assert task_names == ["dummy-running-br1", "dummy-scheduled-blue-db", "dummy-scheduled-br1-db"]
    assert result.data["InfrahubTask"]["count"] == len(task_names)


async def test_task_query_filter_id(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    delete_flow_runs: None,
    flow_runs_data: dict[str, FlowRun],
) -> None:
    dummy_completed_br1_db = flow_runs_data["dummy-completed-br1-db"]
    dummy_running_br1 = flow_runs_data["dummy-running-br1"]

    query = Query(
        query={
            "InfrahubTask": {
                "@filters": {"ids": [str(dummy_completed_br1_db.id), str(dummy_running_br1.id)]},
                "count": None,
                "edges": {"node": {"id": None, "title": None}},
            }
        }
    )

    result = await run_query(
        db=db,
        branch=default_branch,
        query=query.render(),
        variables={},
    )
    assert result.errors is None
    assert result.data

    task_names = sorted([task["node"]["title"] for task in result.data["InfrahubTask"]["edges"]])
    assert task_names == [
        "dummy-completed-br1-db",
        "dummy-running-br1",
    ]
    assert result.data["InfrahubTask"]["count"] == len(task_names)


async def test_task_query_filter_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    delete_flow_runs: None,
    flow_runs_data: dict[str, FlowRun],
) -> None:
    QUERY = """
    query TaskQuery(
        $branch_name: String!
    ) {
        InfrahubTask(branch: $branch_name) {
            count
            edges {
                node {
                    id
                    title
                }
            }
        }
    }
    """
    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY,
        variables={"branch_name": "branch1"},
    )
    assert result.errors is None
    assert result.data

    task_names = sorted([task["node"]["title"] for task in result.data["InfrahubTask"]["edges"]])
    assert task_names == [
        "dummy-completed-account-br1-db",
        "dummy-completed-br1-db",
        "dummy-running-br1",
        "dummy-running-br1-db",
        "dummy-scheduled-br1-db",
    ]
    assert result.data["InfrahubTask"]["count"] == len(task_names)


async def test_task_query_filter_state(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    delete_flow_runs: None,
    flow_runs_data: dict[str, FlowRun],
) -> None:
    QUERY = """
    query {
        InfrahubTask(state: [RUNNING, COMPLETED]) {
            count
            edges {
                node {
                    id
                    title
                }
            }
        }
    }
    """
    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY,
        variables={},
    )
    assert result.errors is None
    assert result.data

    task_names = sorted([task["node"]["title"] for task in result.data["InfrahubTask"]["edges"]])
    assert task_names == [
        "dummy-completed-account-br1-db",
        "dummy-completed-br1-db",
        "dummy-completed-no-branch",
        "dummy-running-br1",
        "dummy-running-br1-db",
    ]
    assert result.data["InfrahubTask"]["count"] == len(task_names)


async def test_task_query_partial_text(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    delete_flow_runs: None,
    flow_runs_data: dict[str, FlowRun],
) -> None:
    QUERY = """
    query {
        InfrahubTask(q: "br1") {
            count
            edges {
                node {
                    id
                    title
                }
            }
        }
    }
    """
    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY,
        variables={},
    )
    assert result.errors is None
    assert result.data

    task_names = sorted([task["node"]["title"] for task in result.data["InfrahubTask"]["edges"]])
    assert task_names == [
        "dummy-completed-account-br1-db",
        "dummy-completed-br1-db",
        "dummy-running-br1",
        "dummy-running-br1-db",
        "dummy-scheduled-br1-db",
    ]
    assert result.data["InfrahubTask"]["count"] == len(task_names)


async def test_task_query_filter_node(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    tag_blue: Node,
    tag_red: Node,
    account_bob: Node,
    account_bill: Node,
    delete_flow_runs: None,
    flow_runs_data: dict[str, FlowRun],
) -> None:
    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY_TASK,
        variables={"related_nodes": [tag_blue.get_id()]},
    )
    assert result.errors is None
    assert result.data

    flow = flow_runs_data["dummy-scheduled-blue-db"]
    assert result.data["InfrahubTask"]["edges"][0] == {
        "node": {
            "conclusion": "unknown",
            "created_at": flow.created.isoformat(),
            "id": str(flow.id),
            "state": "SCHEDULED",
            "progress": None,
            "branch": None,
            "tags": ["infrahub.app", f"infrahub.app/node/{tag_blue.get_id()}", "infrahub.app/database-change"],
            "parameters": {"firstname": "xxxx", "lastname": "yyy"},
            "related_node": tag_blue.get_id(),
            "related_node_kind": "BuiltinTag",
            "related_nodes": [
                {
                    "id": tag_blue.get_id(),
                    "kind": "BuiltinTag",
                },
            ],
            "title": flow.name,
            "updated_at": flow.updated.isoformat(),
            "start_time": None,
            "workflow": "dummy-flow",
        }
    }

    # ----------------------------------------------
    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY_TASK,
        variables={"related_nodes": [account_bob.get_id()]},
    )
    assert result.errors is None
    assert result.data

    flow = flow_runs_data["dummy-completed-account-br1-db"]
    assert result.data["InfrahubTask"]["edges"][0] == {
        "node": {
            "conclusion": "success",
            "created_at": flow.created.isoformat(),
            "id": str(flow.id),
            "state": "COMPLETED",
            "progress": None,
            "branch": "branch1",
            "tags": [
                "infrahub.app",
                f"infrahub.app/node/{account_bob.get_id()}",
                f"infrahub.app/node/{tag_red.get_id()}",
                "infrahub.app/branch/branch1",
                "infrahub.app/database-change",
            ],
            "parameters": {"firstname": "xxxx", "lastname": "zzzzz"},
            "related_node": account_bob.get_id(),
            "related_node_kind": "CoreAccount",
            "related_nodes": [
                {
                    "id": account_bob.get_id(),
                    "kind": "CoreAccount",
                },
                {
                    "id": tag_red.get_id(),
                    "kind": "BuiltinTag",
                },
            ],
            "title": flow.name,
            "updated_at": flow.updated.isoformat(),
            "start_time": flow.start_time.isoformat(),
            "workflow": "dummy-flow-broken",
        }
    }

    # ----------------------------------------------
    # Query with a related node not associated with any tasks
    # ----------------------------------------------
    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY_TASK,
        variables={"related_nodes": [account_bill.get_id()]},
    )
    assert result.errors is None
    assert result.data

    task_names = sorted([task["node"]["title"] for task in result.data["InfrahubTask"]["edges"]])
    assert task_names == []
    assert result.data["InfrahubTask"]["count"] == len(task_names)


async def test_task_query_both(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    tag_blue: Node,
    account_bob: Node,
    delete_flow_runs: None,
    flow_runs_data: dict[str, FlowRun],
) -> None:
    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY_TASK_WITH_LOGS,
        variables={},
    )
    assert result.errors is None
    assert result.data

    task_names = sorted([task["node"]["title"] for task in result.data["InfrahubTask"]["edges"]])
    assert task_names == [
        "dummy-completed-account-br1-db",
        "dummy-completed-br1-db",
        "dummy-completed-no-branch",
        "dummy-running-br1",
        "dummy-running-br1-db",
        "dummy-scheduled-blue-db",
        "dummy-scheduled-br1-db",
    ]
    assert result.data["InfrahubTask"]["count"] == len(task_names)


async def test_task_query_with_log_offset(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    tag_blue: Node,
    account_bob: Node,
    delete_flow_runs: None,
    flow_runs_data: dict[str, FlowRun],
) -> None:
    """In unit tests logs are not forwarded to the Prefect server for unknown reasons.

    Therefore this test mainly tests log_offset and log_limit do not break the query when they are specified,
    but their logic itself is not tested on a large amount of logs.
    """
    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY_TASK_WITH_LOG_OFFSET,
        variables={},
    )
    assert result.errors is None
    assert result.data

    task_names = sorted([task["node"]["title"] for task in result.data["InfrahubTask"]["edges"]])
    assert task_names == [
        "dummy-completed-account-br1-db",
        "dummy-completed-br1-db",
        "dummy-completed-no-branch",
        "dummy-running-br1",
        "dummy-running-br1-db",
        "dummy-scheduled-blue-db",
        "dummy-scheduled-br1-db",
    ]
    assert result.data["InfrahubTask"]["count"] == len(task_names)


async def test_task_branch_status(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    tag_blue: Node,
    account_bob: Node,
    delete_flow_runs: None,
    flow_runs_data: dict[str, FlowRun],
) -> None:
    QUERY = """
    query TaskQuery(
        $branch_name: String!
    ) {
        InfrahubTaskBranchStatus(branch: $branch_name) {
            count
            edges {
                node {
                    id
                    title
                }
            }
        }
    }
    """
    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY,
        variables={"branch_name": "branch1"},
    )
    assert result.errors is None
    assert result.data

    task_names = sorted([task["node"]["title"] for task in result.data["InfrahubTaskBranchStatus"]["edges"]])
    assert task_names == ["dummy-running-br1-db", "dummy-scheduled-br1-db"]
    assert result.data["InfrahubTaskBranchStatus"]["count"] == len(task_names)


async def test_task_query_progress(
    db: InfrahubDatabase,
    default_branch: Branch,
    prefect_client: PrefectClient,
    register_core_models_schema: None,
    tag_red: Node,
) -> None:
    flow = await prefect_client.create_flow_run(
        flow=dummy_flow,
        name="dummy-running-red_tag",
        parameters={"firstname": "xxxx", "lastname": "yyy"},
        tags=[TAG_NAMESPACE, WorkflowTag.RELATED_NODE.render(identifier=tag_red.get_id())],
        state=State(type="RUNNING"),
    )

    await prefect_client.create_artifact(
        artifact=ArtifactRequest(
            type="progress",
            key="infrahub-task-progression",
            description="progress bar",
            flow_run_id=flow.id,
            data=33.33,
        )
    )

    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY_TASK,
        variables={"related_nodes": [tag_red.get_id()]},
    )

    assert result.errors is None
    assert result.data

    assert result.data["InfrahubTask"]["edges"][0] == {
        "node": {
            "conclusion": "unknown",
            "created_at": flow.created.isoformat(),
            "id": str(flow.id),
            "state": "RUNNING",
            "progress": 33.33,
            "branch": None,
            "tags": ["infrahub.app", f"infrahub.app/node/{tag_red.get_id()}"],
            "parameters": {"firstname": "xxxx", "lastname": "yyy"},
            "related_node": tag_red.get_id(),
            "related_node_kind": "BuiltinTag",
            "related_nodes": [
                {
                    "id": tag_red.get_id(),
                    "kind": "BuiltinTag",
                },
            ],
            "title": flow.name,
            "updated_at": flow.updated.isoformat(),
            "start_time": flow.start_time.isoformat(),
            "workflow": "dummy-flow",
        }
    }


async def test_task_query_unresolvable_related_node(
    db: InfrahubDatabase,
    default_branch: Branch,
    prefect_client: PrefectClient,
    register_core_models_schema: None,
    tag_blue: Node,
) -> None:
    """A related-node tag whose kind cannot be resolved is omitted while resolvable ones are still returned."""
    unresolvable_id = "0177c800-0000-0000-0000-0000000000ff"
    flow = await prefect_client.create_flow_run(
        flow=dummy_flow,
        name="dummy-unresolvable-related-node",
        parameters={"firstname": "xxxx", "lastname": "yyy"},
        tags=[
            TAG_NAMESPACE,
            WorkflowTag.RELATED_NODE.render(identifier=tag_blue.get_id()),
            WorkflowTag.RELATED_NODE.render(identifier=unresolvable_id),
        ],
        state=State(type="RUNNING"),
    )

    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY_TASK,
        variables={"related_nodes": [unresolvable_id]},
    )

    assert result.errors is None
    assert result.data

    edges = result.data["InfrahubTask"]["edges"]
    assert len(edges) == 1
    node = edges[0]["node"]
    assert node["id"] == str(flow.id)
    assert node["related_nodes"] == [{"id": tag_blue.get_id(), "kind": "BuiltinTag"}]
    assert node["related_node"] == tag_blue.get_id()
    assert node["related_node_kind"] == "BuiltinTag"


async def test_task_no_count(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    tag_blue: Node,
    account_bob: Node,
    delete_flow_runs: None,
    flow_runs_data: dict[str, FlowRun],
) -> None:
    QUERY = """
    query TaskQuery {
        InfrahubTask {
            edges {
                node {
                    conclusion
                    title
                    state
                }
            }
        }
    }
    """

    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY,
        variables={},
    )

    assert result.errors is None
    task_names = sorted([task["node"]["title"] for task in result.data["InfrahubTask"]["edges"]])
    assert task_names == [
        "dummy-completed-account-br1-db",
        "dummy-completed-br1-db",
        "dummy-completed-no-branch",
        "dummy-running-br1",
        "dummy-running-br1-db",
        "dummy-scheduled-blue-db",
        "dummy-scheduled-br1-db",
    ]


async def test_task_query_polymorphic_typing(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    prefect_client: PrefectClient,
    delete_flow_runs: None,
    flow_runs_data: dict[str, FlowRun],
) -> None:
    """A webhook-send run resolves to the delivery type; every other run stays a plain task node."""
    delivery = await prefect_client.create_flow_run(
        flow=webhook_send,
        name="webhook-send-completed",
        parameters={
            "webhook_id": "17b3b2f0-89aa-4fdd-8beb-c1e5b0e5d661",
            "webhook_kind": "CoreStandardWebhook",
            "webhook_name": "component-test-webhook",
            "payload": {"event_type": "branch.created"},
        },
        tags=[TAG_NAMESPACE],
        state=State(type="COMPLETED"),
    )

    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY_TASK_TYPED,
        variables={},
    )
    assert result.errors is None
    assert result.data

    nodes = {edge["node"]["title"]: edge["node"] for edge in result.data["InfrahubTask"]["edges"]}

    delivery_node = nodes["webhook-send-completed"]
    assert delivery_node["__typename"] == "WebhookDeliveryTask"
    assert delivery_node["id"] == str(delivery.id)
    assert delivery_node["workflow"] == "webhook-send"
    assert delivery_node["available_actions"] == [
        {"action": "RETRY", "available": True, "unavailability_reason": None},
        {"action": "CANCEL", "available": False, "unavailability_reason": "Delivery already settled"},
    ]
    # The captured request/response artifact is not written yet: the delivery-specific fields resolve to null.
    assert delivery_node["http_request"] is None
    assert delivery_node["http_response"] is None
    assert delivery_node["error"] is None

    dummy_node = nodes["dummy-completed-br1-db"]
    assert dummy_node["__typename"] == "TaskNode"
    assert dummy_node["workflow"] == "dummy-flow"
    assert dummy_node["available_actions"] == []
    # The classified error is a common field carried by every task, null when the task has none.
    assert dummy_node["error"] is None
    assert "http_request" not in dummy_node


async def test_task_query_artifact_check_tasks_expose_retry_and_never_cancel(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    prefect_client: PrefectClient,
    delete_flow_runs: None,
) -> None:
    """Retry is blocked while running and denied without a permission manager after completion."""
    for name, flow, state in (
        ("artifact-target-completed", check_artifact_target, "COMPLETED"),
        ("artifact-target-failed", check_artifact_target, "FAILED"),
        ("artifact-target-running", check_artifact_target, "RUNNING"),
        ("artifact-definition-completed", validate_artifacts_generation, "COMPLETED"),
        ("artifact-definition-scheduled", validate_artifacts_generation, "SCHEDULED"),
    ):
        await prefect_client.create_flow_run(
            flow=flow, name=name, parameters={"model": {}}, tags=[TAG_NAMESPACE], state=State(type=state)
        )

    result = await run_query(db=db, branch=default_branch, query=QUERY_TASK_TYPED, variables={})

    assert result.errors is None
    assert result.data
    retry_refused = [
        {
            "action": "RETRY",
            "available": False,
            "unavailability_reason": (
                "You need permission to view the proposed change, artifact validator and artifact checks to retry."
            ),
        }
    ]
    retry_blocked = [
        {"action": "RETRY", "available": False, "unavailability_reason": "Artifact check still in progress"}
    ]
    assert len(result.data["InfrahubTask"]["edges"]) == 5
    assert {
        edge["node"]["title"]: (
            edge["node"]["__typename"],
            edge["node"]["workflow"],
            edge["node"]["available_actions"],
        )
        for edge in result.data["InfrahubTask"]["edges"]
    } == {
        "artifact-target-completed": ("TaskNode", "git-repository-check-artifact-create", retry_refused),
        "artifact-target-failed": ("TaskNode", "git-repository-check-artifact-create", retry_refused),
        "artifact-target-running": ("TaskNode", "git-repository-check-artifact-create", retry_blocked),
        "artifact-definition-completed": ("TaskNode", "artifacts-generation-validation", retry_refused),
        "artifact-definition-scheduled": ("TaskNode", "artifacts-generation-validation", retry_blocked),
    }


async def test_task_query_fragment_selecting_only_common_fields(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    prefect_client: PrefectClient,
    delete_flow_runs: None,
) -> None:
    """An inline fragment matches a delivery even when it selects no delivery-specific field.

    The concrete type is resolved from the run's workflow name, which nothing in this selection
    names explicitly — the fragment's fields are all common ones — so this guards the invariant
    that the discriminant is fetched with the runs rather than derived from the selected fields.
    """
    delivery = await prefect_client.create_flow_run(
        flow=webhook_send,
        name="webhook-send-fragment",
        parameters={
            "webhook_id": "17b3b2f0-89aa-4fdd-8beb-c1e5b0e5d661",
            "webhook_kind": "CoreStandardWebhook",
            "webhook_name": "fragment-test-webhook",
            "payload": {"event_type": "branch.created"},
        },
        tags=[TAG_NAMESPACE],
        state=State(type="COMPLETED"),
    )

    QUERY = """
    query {
      InfrahubTask {
        edges {
          node {
            id
            ... on WebhookDeliveryTask {
                title
                state
            }
          }
        }
      }
    }
    """

    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY,
        variables={},
    )
    assert result.errors is None
    assert result.data

    node = result.data["InfrahubTask"]["edges"][0]["node"]
    assert node == {
        "id": str(delivery.id),
        "title": "webhook-send-fragment",
        "state": "COMPLETED",
    }


async def test_task_only_count(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    tag_blue: Node,
    account_bob: Node,
    delete_flow_runs: None,
    flow_runs_data: dict[str, FlowRun],
) -> None:
    QUERY = """
    query TaskQuery {
        InfrahubTask {
            count
        }
    }
    """

    result = await run_query(
        db=db,
        branch=default_branch,
        query=QUERY,
        variables={},
    )

    assert result.errors is None
    assert result.data["InfrahubTask"]["count"] == 7


QUERY_TASK_BY_WORKFLOW_TYPE = """
query TaskQuery($workflow_type: [WorkflowType], $state: [StateType], $since: DateTime) {
  InfrahubTask(workflow_type: $workflow_type, state: $state, expected_start_after: $since) {
    count
    edges {
      node {
        title
        workflow_type
      }
    }
  }
}
"""

QUERY_TASK_BY_PERIOD = """
query TaskQuery($since: DateTime, $until: DateTime) {
  InfrahubTask(workflow_type: [INTERNAL], expected_start_after: $since, expected_start_before: $until) {
    count
    edges {
      node {
        title
      }
    }
  }
}
"""

QUERY_TASK_BY_ID = """
query TaskQuery($ids: [String]) {
  InfrahubTask(ids: $ids) {
    count
    edges {
      node {
        title
      }
    }
  }
}
"""

INTERNAL_TAG = WorkflowTag.WORKFLOWTYPE.render(identifier=WorkflowType.INTERNAL.value)
CORE_TAG = WorkflowTag.WORKFLOWTYPE.render(identifier=WorkflowType.CORE.value)
NOW = datetime.now(tz=UTC)


@pytest.fixture
async def workflow_type_runs(prefect_client: PrefectClient) -> None:
    await prefect_client.create_flow_run(
        flow=dummy_flow, name="core-completed", tags=[TAG_NAMESPACE, CORE_TAG], state=State(type="COMPLETED")
    )
    await prefect_client.create_flow_run(
        flow=dummy_flow,
        name="internal-tagged-at-run-time",
        tags=[TAG_NAMESPACE, INTERNAL_TAG],
        state=State(type="COMPLETED"),
    )
    await prefect_client.create_flow_run(
        flow=dummy_flow, name="internal-completed", tags=[INTERNAL_TAG], state=State(type="COMPLETED")
    )
    await prefect_client.create_flow_run(
        flow=dummy_flow, name="internal-failed", tags=[INTERNAL_TAG], state=State(type="FAILED")
    )
    cancelled = await prefect_client.create_flow_run(
        flow=dummy_flow,
        name="internal-cancelled-before-start",
        tags=[INTERNAL_TAG],
        state=Scheduled(scheduled_time=NOW - timedelta(hours=1)),
    )
    await prefect_client.set_flow_run_state(flow_run_id=cancelled.id, state=Cancelled(), force=True)
    old = await prefect_client.create_flow_run(
        flow=dummy_flow,
        name="internal-old",
        tags=[INTERNAL_TAG],
        state=Scheduled(scheduled_time=NOW - timedelta(days=3)),
    )
    await prefect_client.set_flow_run_state(flow_run_id=old.id, state=Completed(), force=True)


class TestTaskQueryWorkflowType:
    async def test_default_query_keeps_namespaced_runs_and_hides_internal_runs(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: None,
        delete_flow_runs: None,
        workflow_type_runs: None,
    ) -> None:
        result = await run_query(db=db, branch=default_branch, query=QUERY_TASK_BY_WORKFLOW_TYPE, variables={})

        assert result.errors is None
        assert result.data
        nodes = result.data["InfrahubTask"]["edges"]
        assert sorted(node["node"]["title"] for node in nodes) == ["core-completed", "internal-tagged-at-run-time"]
        assert result.data["InfrahubTask"]["count"] == 2

    async def test_internal_type_returns_every_internal_run(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: None,
        delete_flow_runs: None,
        workflow_type_runs: None,
    ) -> None:
        result = await run_query(
            db=db, branch=default_branch, query=QUERY_TASK_BY_WORKFLOW_TYPE, variables={"workflow_type": ["INTERNAL"]}
        )

        assert result.errors is None
        assert result.data
        nodes = [edge["node"] for edge in result.data["InfrahubTask"]["edges"]]
        assert sorted(node["title"] for node in nodes) == [
            "internal-cancelled-before-start",
            "internal-completed",
            "internal-failed",
            "internal-old",
            "internal-tagged-at-run-time",
        ]
        assert {node["workflow_type"] for node in nodes} == {"INTERNAL"}
        assert result.data["InfrahubTask"]["count"] == 5

    async def test_every_type_returns_every_run(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: None,
        delete_flow_runs: None,
        workflow_type_runs: None,
        prefect_client: PrefectClient,
    ) -> None:
        await prefect_client.create_flow_run(
            flow=dummy_flow, name="namespaced-without-type", tags=[TAG_NAMESPACE], state=State(type="COMPLETED")
        )
        await prefect_client.create_flow_run(flow=dummy_flow, name="untagged", tags=[], state=State(type="FAILED"))

        result = await run_query(
            db=db,
            branch=default_branch,
            query=QUERY_TASK_BY_WORKFLOW_TYPE,
            variables={"workflow_type": ["CORE", "USER", "INTERNAL"]},
        )

        assert result.errors is None
        assert result.data
        assert sorted(edge["node"]["title"] for edge in result.data["InfrahubTask"]["edges"]) == [
            "core-completed",
            "internal-cancelled-before-start",
            "internal-completed",
            "internal-failed",
            "internal-old",
            "internal-tagged-at-run-time",
            "namespaced-without-type",
            "untagged",
        ]
        assert result.data["InfrahubTask"]["count"] == 8

    async def test_internal_run_is_found_by_id_without_a_type(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: None,
        delete_flow_runs: None,
        prefect_client: PrefectClient,
    ) -> None:
        internal_run = await prefect_client.create_flow_run(
            flow=dummy_flow, name="internal-opened-by-id", tags=[INTERNAL_TAG], state=State(type="COMPLETED")
        )

        result = await run_query(
            db=db,
            branch=default_branch,
            query=QUERY_TASK_BY_ID,
            variables={"ids": [str(internal_run.id)]},
        )

        assert result.errors is None
        assert result.data
        assert [edge["node"]["title"] for edge in result.data["InfrahubTask"]["edges"]] == ["internal-opened-by-id"]
        assert result.data["InfrahubTask"]["count"] == 1

    async def test_limit_above_the_prefect_maximum_is_rejected_when_runs_are_read(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: None,
        delete_flow_runs: None,
    ) -> None:
        result = await run_query(
            db=db,
            branch=default_branch,
            query="query { InfrahubTask(limit: 201) { count edges { node { id } } } }",
            variables={},
        )

        assert result.errors is not None
        assert [error.message for error in result.errors] == ["limit cannot be greater than 200"]

    async def test_limit_above_the_prefect_maximum_is_accepted_by_a_count(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: None,
        delete_flow_runs: None,
        workflow_type_runs: None,
    ) -> None:
        result = await run_query(
            db=db,
            branch=default_branch,
            query="query { InfrahubTask(limit: 201) { count } }",
            variables={},
        )

        assert result.errors is None
        assert result.data
        assert result.data["InfrahubTask"]["count"] == 2

    async def test_period_start_without_a_timezone_is_rejected(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: None,
        delete_flow_runs: None,
    ) -> None:
        result = await run_query(
            db=db,
            branch=default_branch,
            query=QUERY_TASK_BY_PERIOD,
            variables={"since": "2026-12-01T10:00:00", "until": None},
        )

        assert result.errors is not None
        assert [error.message for error in result.errors] == ["expected_start_after must include a timezone"]

    async def test_internal_type_combines_with_state(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: None,
        delete_flow_runs: None,
        workflow_type_runs: None,
    ) -> None:
        result = await run_query(
            db=db,
            branch=default_branch,
            query=QUERY_TASK_BY_WORKFLOW_TYPE,
            variables={"workflow_type": ["INTERNAL"], "state": ["FAILED"]},
        )

        assert result.errors is None
        assert result.data
        assert [edge["node"]["title"] for edge in result.data["InfrahubTask"]["edges"]] == ["internal-failed"]
        assert result.data["InfrahubTask"]["count"] == 1

    async def test_expected_start_after_keeps_runs_cancelled_before_they_started(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: None,
        delete_flow_runs: None,
        workflow_type_runs: None,
    ) -> None:
        result = await run_query(
            db=db,
            branch=default_branch,
            query=QUERY_TASK_BY_WORKFLOW_TYPE,
            variables={"workflow_type": ["INTERNAL"], "since": (NOW - timedelta(days=1)).isoformat()},
        )

        assert result.errors is None
        assert result.data
        assert sorted(edge["node"]["title"] for edge in result.data["InfrahubTask"]["edges"]) == [
            "internal-cancelled-before-start",
            "internal-completed",
            "internal-failed",
            "internal-tagged-at-run-time",
        ]
        assert result.data["InfrahubTask"]["count"] == 4

    async def test_expected_start_before_leaves_out_runs_planned_later(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: None,
        delete_flow_runs: None,
        workflow_type_runs: None,
        prefect_client: PrefectClient,
    ) -> None:
        # Runs without a planned time expect to start at creation, which can be minutes after the module-level NOW.
        now = datetime.now(tz=UTC)
        await prefect_client.create_flow_run(
            flow=dummy_flow,
            name="internal-planned-later",
            tags=[INTERNAL_TAG],
            state=Scheduled(scheduled_time=now + timedelta(hours=1)),
        )

        result = await run_query(
            db=db,
            branch=default_branch,
            query=QUERY_TASK_BY_PERIOD,
            variables={
                "since": (now - timedelta(days=1)).isoformat(),
                "until": (now + timedelta(minutes=1)).isoformat(),
            },
        )

        assert result.errors is None
        assert result.data
        assert sorted(edge["node"]["title"] for edge in result.data["InfrahubTask"]["edges"]) == [
            "internal-cancelled-before-start",
            "internal-completed",
            "internal-failed",
            "internal-tagged-at-run-time",
        ]
        assert result.data["InfrahubTask"]["count"] == 4


QUERY_SCHEDULED_WORKFLOWS = """
query {
  InfrahubTaskScheduledWorkflows {
    count
    edges {
      name
      workflow_type
      schedules
      paused
      failed_count
      cancelled_count
      window_start
      latest_run {
        state
      }
    }
  }
}
"""


@pytest.fixture
async def clean_up_deadlocks_runs(prefect_client: PrefectClient) -> UUID:
    flow_id = await prefect_client.create_flow_from_name(CLEAN_UP_DEADLOCKS.name)
    deployment_id = await prefect_client.create_deployment(
        flow_id=flow_id,
        name=CLEAN_UP_DEADLOCKS.name,
        schedules=[DeploymentScheduleCreate(schedule=CronSchedule(cron="* * * * *"))],
        paused=True,
    )
    now = datetime.now(tz=UTC)

    completed = await prefect_client.create_flow_run_from_deployment(
        deployment_id=deployment_id, state=Scheduled(scheduled_time=now - timedelta(minutes=30))
    )
    await prefect_client.set_flow_run_state(flow_run_id=completed.id, state=Completed(), force=True)
    cancelled = await prefect_client.create_flow_run_from_deployment(
        deployment_id=deployment_id, state=Scheduled(scheduled_time=now - timedelta(minutes=20))
    )
    await prefect_client.set_flow_run_state(flow_run_id=cancelled.id, state=Cancelled(), force=True)
    failed = await prefect_client.create_flow_run_from_deployment(
        deployment_id=deployment_id, state=Scheduled(scheduled_time=now - timedelta(minutes=10))
    )
    await prefect_client.set_flow_run_state(flow_run_id=failed.id, state=Failed(), force=True)
    old_failure = await prefect_client.create_flow_run_from_deployment(
        deployment_id=deployment_id, state=Scheduled(scheduled_time=now - timedelta(days=3))
    )
    await prefect_client.set_flow_run_state(flow_run_id=old_failure.id, state=Failed(), force=True)
    await prefect_client.create_flow_run_from_deployment(
        deployment_id=deployment_id, state=Scheduled(scheduled_time=now + timedelta(minutes=5))
    )
    return deployment_id


async def test_scheduled_workflows_summarize_the_last_24_hours(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    delete_flow_runs: None,
    clean_up_deadlocks_runs: UUID,
) -> None:
    result = await run_query(db=db, branch=default_branch, query=QUERY_SCHEDULED_WORKFLOWS, variables={})

    assert result.errors is None
    assert result.data
    summaries = {edge["name"]: edge for edge in result.data["InfrahubTaskScheduledWorkflows"]["edges"]}
    summary = summaries[CLEAN_UP_DEADLOCKS.name]
    assert summary["workflow_type"] == "INTERNAL"
    assert summary["schedules"] == ["* * * * *"]
    assert summary["paused"] is True
    assert summary["failed_count"] == 1
    assert summary["cancelled_count"] == 1
    assert summary["latest_run"]["state"] == "FAILED"


async def test_a_late_run_that_has_not_started_is_the_latest_run(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    delete_flow_runs: None,
    clean_up_deadlocks_runs: UUID,
    prefect_client: PrefectClient,
) -> None:
    await prefect_client.create_flow_run_from_deployment(
        deployment_id=clean_up_deadlocks_runs,
        state=Scheduled(scheduled_time=datetime.now(tz=UTC) - timedelta(minutes=5)),
    )

    result = await run_query(db=db, branch=default_branch, query=QUERY_SCHEDULED_WORKFLOWS, variables={})

    assert result.errors is None
    assert result.data
    summaries = {edge["name"]: edge for edge in result.data["InfrahubTaskScheduledWorkflows"]["edges"]}
    assert summaries[CLEAN_UP_DEADLOCKS.name]["latest_run"]["state"] == "SCHEDULED"
