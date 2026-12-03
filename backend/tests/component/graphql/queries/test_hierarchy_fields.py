from infrahub.core.branch import Branch
from infrahub.core.node import Node
from infrahub.database import InfrahubDatabase
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.graphql import graphql


async def test_hierarchical_location_ancestors_of_every_listed_node_are_read_with_one_query(
    db: InfrahubDatabase, default_branch: Branch, hierarchical_location_data: dict[str, Node]
) -> None:
    query = """
    query {
        LocationRack {
            edges {
                node {
                    name { value }
                    ancestors { count edges { node { name { value } } } }
                }
            }
        }
    }
    """
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    counting_db = CountingInfrahubDatabase.from_db(db=db)
    gql_params.context.db = counting_db
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert result.errors is None
    assert result.data
    ancestors_by_rack = {
        edge["node"]["name"]["value"]: [
            ancestor["node"]["name"]["value"] for ancestor in edge["node"]["ancestors"]["edges"]
        ]
        for edge in result.data["LocationRack"]["edges"]
    }
    assert ancestors_by_rack == {
        "beijing-r1": ["asia", "beijing"],
        "beijing-r2": ["asia", "beijing"],
        "chicago-r1": ["chicago", "north-america"],
        "chicago-r2": ["chicago", "north-america"],
        "london-r1": ["europe", "london"],
        "london-r2": ["europe", "london"],
        "paris-r1": ["europe", "paris"],
        "paris-r2": ["europe", "paris"],
        "seattle-r1": ["north-america", "seattle"],
        "seattle-r2": ["north-america", "seattle"],
        "singapore-r1": ["asia", "singapore"],
        "singapore-r2": ["asia", "singapore"],
    }
    assert {edge["node"]["ancestors"]["count"] for edge in result.data["LocationRack"]["edges"]} == {2}
    assert counting_db.count_for("node_get_hierarchy") == 1
    assert counting_db.count_for("node_get_hierarchy_count") == 12
