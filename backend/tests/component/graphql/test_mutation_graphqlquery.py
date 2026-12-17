import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.node import Node
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase
from infrahub.graphql.error_formatter import catalogue_error_formatter
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.graphql import graphql


async def test_create_query_no_vars(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    query_value = """
    query MyQuery {
        CoreRepository {
            edges {
                node {
                    name {
                        value
                    }
                }
            }
        }
    }
    mutation MyMutation {
        CoreRepositoryCreate (data: {
            name: { value: "query1"},
            location: { value: "location1"},
        }) {
            ok
        }
    }
    """

    query = """
    mutation {
        CoreGraphQLQueryCreate(
            data: {
                name: { value: "query1"},
                query: { value: "%s" }}) {
            ok
            object {
                id
            }
        }
    }
    """ % query_value.replace("\n", " ").replace('"', '\\"')
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert result.errors is None
    assert result.data
    assert result.data["CoreGraphQLQueryCreate"]["ok"] is True
    query_id = result.data["CoreGraphQLQueryCreate"]["object"]["id"]
    assert len(query_id) == 36  # length of an UUID

    query1 = await registry.manager.get_one(id=query_id, db=db)
    assert query1.depth.value == 6
    assert query1.height.value == 7
    assert query1.operations.value == ["mutation", "query"]
    assert query1.variables.value == []
    assert query1.models.value == [InfrahubKind.REPOSITORY]


async def test_create_query_with_vars(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    query_value = """
    query MyQuery {
        CoreRepository {
            edges {
                node {
                    name {
                        value
                    }
                    tags {
                        edges {
                            node {
                                id
                            }
                        }
                    }
                }
            }
        }
    }
    mutation MyMutation($myvar: String) {
        CoreRepositoryCreate (data: {
            name: { value: $myvar},
            location: { value: "location1"},
        }) {
            ok
        }
    }
    """

    query = """
    mutation {
        CoreGraphQLQueryCreate(
            data: {
                name: { value: "query2"},
                query: { value: "%s" }}) {
            ok
            object {
                id
            }
        }
    }
    """ % query_value.replace("\n", " ").replace('"', '\\"')

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert result.errors is None
    assert result.data
    assert result.data["CoreGraphQLQueryCreate"]["ok"] is True
    query_id = result.data["CoreGraphQLQueryCreate"]["object"]["id"]
    assert len(query_id) == 36  # length of an UUID

    query2 = await registry.manager.get_one(id=query_id, db=db)
    assert query2.depth.value == 8
    assert query2.height.value == 11
    assert query2.operations.value == ["mutation", "query"]
    assert query2.variables.value == [{"default_value": None, "name": "myvar", "required": False, "type": "String"}]
    assert query2.models.value == [InfrahubKind.TAG, InfrahubKind.REPOSITORY]


async def test_update_query(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    query_create = """
    query MyQuery {
        CoreRepository {
            edges {
                node {
                    name {
                        value
                    }
                }
            }
        }
    }
    """

    obj = await Node.init(db=db, branch=default_branch, schema=InfrahubKind.GRAPHQLQUERY)
    await obj.new(
        db=db,
        name="query1",
        query=query_create,
        depth=6,
        height=7,
        operations=["query"],
        variables=[],
        models=[InfrahubKind.REPOSITORY],
    )
    await obj.save(db=db)

    query_update = """
    query MyQuery {
        CoreRepository {
            edges {
                node {
                    name {
                        value
                    }
                    tags {
                        edges {
                            node {
                                id
                            }
                        }
                    }
                }
            }
        }
    }
    mutation MyMutation {
        CoreRepositoryCreate (data: {
            name: { value: "query1"},
            location: { value: "location1"},
        }) {
            ok
        }
    }
    """

    query = """
    mutation {
        CoreGraphQLQueryUpdate(
            data: {
                id: "%s"
                query: { value: "%s" }}) {
            ok
            object {
                id
            }
        }
    }
    """ % (
        obj.id,
        query_update.replace("\n", " ").replace('"', '\\"'),
    )
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert result.errors is None
    assert result.data
    assert result.data["CoreGraphQLQueryUpdate"]["ok"] is True

    obj2 = await registry.manager.get_one(id=obj.id, db=db)
    assert obj2.depth.value == 8
    assert obj2.height.value == 11
    assert obj2.operations.value == ["mutation", "query"]
    assert obj2.variables.value == []
    assert obj2.models.value == [InfrahubKind.TAG, InfrahubKind.REPOSITORY]


async def test_update_query_no_update(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    query_create = """
    query MyQuery {
        CoreRepository {
            edges {
                node {
                    name {
                        value
                    }
                }
            }
        }
    }
    """

    obj = await Node.init(db=db, branch=default_branch, schema=InfrahubKind.GRAPHQLQUERY)
    await obj.new(
        db=db,
        name="query1",
        query=query_create,
        depth=6,
        height=7,
        operations=["query"],
        variables=[],
        models=[InfrahubKind.REPOSITORY],
    )
    await obj.save(db=db)

    query = """
    mutation {
        CoreGraphQLQueryUpdate(
            data: {
                id: "%s"
                description: { value: "new description" }}) {
            ok
            object {
                id
            }
        }
    }
    """ % (obj.id)
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert result.errors is None
    assert result.data
    assert result.data["CoreGraphQLQueryUpdate"]["ok"] is True

    obj2 = await registry.manager.get_one(id=obj.id, db=db)
    assert obj2.depth.value == 6
    assert obj2.height.value == 7
    assert obj2.operations.value == ["query"]
    assert obj2.variables.value == []
    assert obj2.models.value == [InfrahubKind.REPOSITORY]


INVALID_QUERY_VALUE = "query { UnknownKind { edges { node { id } } } }"
INVALID_QUERY_MESSAGE = (
    "Query is not valid, [GraphQLError(\"Cannot query field 'UnknownKind' on type 'Query'.\", "
    "locations=[SourceLocation(line=1, column=9)])]"
)


async def test_create_query_invalid(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    query = (
        """
    mutation {
        CoreGraphQLQueryCreate(data: { name: { value: "invalid_query" }, query: { value: "%s" } }) {
            ok
        }
    }
    """
        % INVALID_QUERY_VALUE
    )
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    result = await graphql(schema=gql_params.schema, source=query, context_value=gql_params.context)

    assert result.errors
    assert [error.message for error in result.errors] == [INVALID_QUERY_MESSAGE]
    assert catalogue_error_formatter(result.errors[0])["extensions"]["http_status"] == 422


async def test_update_query_invalid(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    obj = await Node.init(db=db, schema=InfrahubKind.GRAPHQLQUERY)
    await obj.new(db=db, name="valid_query", query="query { CoreRepository { count } }")
    await obj.save(db=db)

    query = """
    mutation {
        CoreGraphQLQueryUpdate(data: { id: "%s", query: { value: "%s" } }) {
            ok
        }
    }
    """ % (obj.id, INVALID_QUERY_VALUE)
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    result = await graphql(schema=gql_params.schema, source=query, context_value=gql_params.context)

    assert result.errors
    assert [error.message for error in result.errors] == [INVALID_QUERY_MESSAGE]
    assert catalogue_error_formatter(result.errors[0])["extensions"]["http_status"] == 422


async def test_create_query_syntax_error(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    query = """
    mutation {
        CoreGraphQLQueryCreate(data: { name: { value: "syntax_error" }, query: { value: "query { CoreRepository {" } }) {
            ok
        }
    }
    """
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    result = await graphql(schema=gql_params.schema, source=query, context_value=gql_params.context)

    assert result.errors
    assert [error.message for error in result.errors] == [
        "Query is not valid, Syntax Error: Expected Name, found <EOF>."
    ]
    assert catalogue_error_formatter(result.errors[0])["extensions"]["http_status"] == 422


UPSERT_QUERY = """
mutation($data: CoreGraphQLQueryUpsertInput!) {
    CoreGraphQLQueryUpsert(data: $data) { ok }
}
"""


@pytest.mark.parametrize("lookup", ["name", "id", "hfid"])
async def test_upsert_query_stores_the_analysis_of_the_new_query(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch, lookup: str
) -> None:
    """The upsert finds the stored query by its name, its ID or its HFID, and then updates it."""
    obj = await Node.init(db=db, schema=InfrahubKind.GRAPHQLQUERY)
    await obj.new(
        db=db,
        name="query1",
        query="query { CoreRepository { count } }",
        depth=2,
        height=2,
        operations=["query"],
        variables=[],
        models=[InfrahubKind.REPOSITORY],
    )
    await obj.save(db=db)
    identifier = {"name": {"name": {"value": "query1"}}, "id": {"id": obj.id}, "hfid": {"hfid": ["query1"]}}[lookup]

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    result = await graphql(
        schema=gql_params.schema,
        source=UPSERT_QUERY,
        context_value=gql_params.context,
        variable_values={
            "data": identifier
            | {"query": {"value": "query($name: String) { BuiltinTag(name__value: $name) { count } }"}}
        },
    )

    assert result.errors is None
    stored = await registry.manager.get_one(id=obj.id, db=db, raise_on_error=True)
    assert stored.variables.value == [{"default_value": None, "name": "name", "required": False, "type": "String"}]
    assert stored.models.value == [InfrahubKind.TAG]
