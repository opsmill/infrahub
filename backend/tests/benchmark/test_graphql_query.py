import os
from collections.abc import Callable
from typing import Any

import pytest

from infrahub import config
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import (
    create_account,
    create_accounts_group,
    create_branch,
    create_default_branch,
    create_global_branch,
    create_no_owner_vertex,
    create_root_node,
    create_super_administrator_role,
)
from infrahub.core.node import Node
from infrahub.core.schema import (
    SchemaRoot,
    core_models,
    internal_schema,
)
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.utils import delete_all_nodes
from infrahub.database import InfrahubDatabase
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.graphql import graphql
from tests.node_creation import create_and_save
from tests.test_data.dataset04 import load_data

NBR_WARMUP = int(os.getenv("INFRAHUB_BENCHMARK_NBR_WARMUP", "5"))


@pytest.fixture(scope="module")
async def reset_environment(db: InfrahubDatabase) -> None:
    registry.delete_all()
    await delete_all_nodes(db=db)
    await create_root_node(db=db)
    await create_no_owner_vertex(db=db)


@pytest.fixture(scope="module")
async def default_branch(reset_environment: None, db: InfrahubDatabase) -> Branch:
    branch = await create_default_branch(db=db)
    await create_global_branch(db=db)
    registry.schema = SchemaManager()
    return branch


@pytest.fixture(scope="module")
async def register_default_schema(db: InfrahubDatabase, default_branch: Branch) -> SchemaBranch:
    schema_branch = registry.schema.get_schema_branch(name=default_branch.name)
    schema_branch.load_schema(schema=SchemaRoot(**internal_schema))
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    schema_branch.process()
    default_branch.update_schema_hash()
    await default_branch.save(db=db)
    return schema_branch


@pytest.fixture(scope="module")
async def dataset04(db: InfrahubDatabase, default_branch: Branch, register_default_schema: SchemaBranch) -> None:
    await load_data(db=db, nbr_query=250)


def test_query_one_model(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    dataset04: None,
) -> None:
    query = """
    query {
        CoreGraphQLQuery {
            count
            edges {
                node {
                    id
                    display_label
                    name {
                        value
                    }
                }
            }
        }
    }
    """
    default_branch.update_schema_hash()
    gql_params = exec_async(prepare_graphql_params, db=db, branch=default_branch)

    for _ in range(NBR_WARMUP):
        exec_async(
            graphql,
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            root_value=None,
            variable_values={},
        )

    aio_benchmark(
        graphql,
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )


def test_query_rel_many(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    dataset04: None,
) -> None:
    query = """
    query {
        CoreGraphQLQuery {
            count
            edges {
                node {
                    id
                    display_label
                    name {
                        value
                    }
                    tags {
                        edges {
                            node {
                                id
                                display_label
                            }
                        }
                    }
                }
            }
        }
    }
    """
    default_branch.update_schema_hash()
    gql_params = exec_async(prepare_graphql_params, db=db, branch=default_branch)

    for _ in range(NBR_WARMUP):
        exec_async(
            graphql,
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            root_value=None,
            variable_values={},
        )

    aio_benchmark(
        graphql,
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )


def test_query_rel_one(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    dataset04: None,
) -> None:
    query = """
    query {
        CoreGraphQLQuery {
            count
            edges {
                node {
                    id
                    display_label
                    name {
                        value
                    }
                    repository {
                        node {
                            id
                            name {
                                value
                            }
                        }
                    }
                }
            }
        }
    }
    """

    default_branch.update_schema_hash()
    gql_params = exec_async(prepare_graphql_params, db=db, branch=default_branch)

    for _ in range(NBR_WARMUP):
        exec_async(
            graphql,
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            root_value=None,
            variable_values={},
        )

    aio_benchmark(
        graphql,
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )


def test_query_rel_one_id_only(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    dataset04: None,
) -> None:
    query = """
    query {
        CoreGraphQLQuery {
            count
            edges {
                node {
                    id
                    display_label
                    name {
                        value
                    }
                    repository {
                        node {
                            id
                        }
                    }
                }
            }
        }
    }
    """

    default_branch.update_schema_hash()
    gql_params = exec_async(prepare_graphql_params, db=db, branch=default_branch)

    for _ in range(NBR_WARMUP):
        exec_async(
            graphql,
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            root_value=None,
            variable_values={},
        )

    aio_benchmark(
        graphql,
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )


# @pytest.mark.xfail(reason="Disabling for now but it's not producing consistent results")
# def test_query_rel_one_filter_rel_many(aio_benchmark, db: InfrahubDatabase, default_branch: Branch, dataset04):
#     query = """
#     query GetTags {
#         CoreGraphQLQuery(tags__name__value: "yellow") {
#             count
#             edges {
#                 node {
#                     id
#                     display_label
#                     repository {
#                         node {
#                             id
#                             name {
#                                 value
#                             }
#                         }
#                     }
#                 }
#             }
#         }
#     }
#     """

#     gql_params = exec_async(
#         prepare_graphql_params, db=db, branch=default_branch
#     )
#     aio_benchmark(
#         graphql,
#         schema=gql_params.schema,
#         source=query,
#         context_value=gql_params.context,
#         root_value=None,
#         variable_values={},
#     )


@pytest.fixture(scope="module")
async def proposed_change(db: InfrahubDatabase, register_default_schema: SchemaBranch) -> tuple[str, AccountSession]:
    author = await create_account(db=db, password=config.SETTINGS.initial.admin_password)
    role = await create_super_administrator_role(db=db)
    await create_accounts_group(db=db, name="Reviewers", roles=[role], accounts=[author])
    branch = await create_branch(db=db, branch_name="checks")
    change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
    await change.new(db=db, name=branch.name, source_branch=branch.name, destination_branch="main")
    await change.save(db=db, user_id=author.id)
    await create_and_save(db=db, schema=InfrahubKind.SCHEMAVALIDATOR, proposed_change=change, conclusion="failure")
    return change.id, AccountSession(account_id=author.id, auth_type=AuthType.API)


def test_proposed_change_actions(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    default_permission_backend: None,
    proposed_change: tuple[str, AccountSession],
) -> None:
    change_id, session = proposed_change
    params = exec_async(prepare_graphql_params, db=db, branch=default_branch, account_session=session)
    kwargs = {
        "schema": params.schema,
        "context_value": params.context,
        "root_value": None,
        "source": """
            query Actions($id: String!) {
                CoreProposedChangeAvailableActions(proposed_change_id: $id) {
                    edges { node { action available unavailability_reason } }
                }
            }
        """,
        "variable_values": {"id": change_id},
    }
    result = exec_async(graphql, **kwargs)
    assert not result.errors
    actions = [edge["node"] for edge in result.data["CoreProposedChangeAvailableActions"]["edges"]]
    assert [action for action in actions if action["action"] == "merge"] == [
        {"action": "merge", "available": False, "unavailability_reason": "Resolve failed checks before merging."}
    ]
    for _ in range(NBR_WARMUP):
        exec_async(graphql, **kwargs)
    aio_benchmark(graphql, **kwargs)
