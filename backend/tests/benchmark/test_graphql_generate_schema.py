from graphql import GraphQLSchema
from pytest_codspeed import BenchmarkFixture

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase
from infrahub.graphql.manager import GraphQLSchemaManager
from infrahub.graphql.registry import registry as graphql_registry


def test_graphql_generate_schema(
    benchmark: BenchmarkFixture,
    db: InfrahubDatabase,
    default_branch: Branch,
    data_schema: None,
    car_person_schema: SchemaBranch,
) -> None:
    schema = registry.schema.get_schema_branch(name=default_branch.name)
    gqlm = GraphQLSchemaManager(schema=schema)
    graphql_schema = benchmark(gqlm.generate)

    assert isinstance(graphql_schema, GraphQLSchema)


def test_graphql_generate_schema_first_build(
    benchmark: BenchmarkFixture,
    db: InfrahubDatabase,
    default_branch: Branch,
    data_schema: None,
    car_person_schema: SchemaBranch,
) -> None:
    schema = registry.schema.get_schema_branch(name=default_branch.name)

    def generate_from_empty_cache() -> GraphQLSchema:
        graphql_registry.clear_cache()
        return GraphQLSchemaManager(schema=schema).generate()

    graphql_schema = benchmark(generate_from_empty_cache)

    assert isinstance(graphql_schema, GraphQLSchema)
