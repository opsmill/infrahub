import os
from collections.abc import Callable
from typing import Any

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.initialization import (
    create_default_branch,
    create_global_branch,
    create_no_owner_vertex,
    create_root_node,
)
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
