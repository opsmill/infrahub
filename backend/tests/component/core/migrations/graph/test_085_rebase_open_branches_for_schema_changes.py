from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.initialization import create_branch
from infrahub.core.migrations.graph.m085_rebase_open_branches_for_schema_changes import Migration085
from infrahub.core.migrations.shared import MigrationInput, MigrationResult
from infrahub.core.node import Node
from infrahub.database.validation import verify_graph

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


async def _graph_fingerprint(db: InfrahubDatabase) -> tuple[dict[str, object], dict[str, object]]:
    """Return every vertex with its labels and properties, and every edge with its ends, type and properties, by element ID."""
    vertices = await db.execute_query(
        query="MATCH (vertex) RETURN elementId(vertex) AS id, labels(vertex) AS labels, properties(vertex) AS properties",
        name="test_graph_fingerprint_vertices",
    )
    edges = await db.execute_query(
        query="""
        MATCH (source)-[edge]->(destination)
        RETURN elementId(edge) AS id, elementId(source) AS source, type(edge) AS type,
            properties(edge) AS properties, elementId(destination) AS destination
        """,
        name="test_graph_fingerprint_edges",
    )
    return (
        {str(vertex.get("id")): (sorted(vertex.get("labels")), dict(vertex.get("properties"))) for vertex in vertices},
        {
            str(edge.get("id")): (
                edge.get("source"),
                edge.get("type"),
                dict(edge.get("properties")),
                edge.get("destination"),
            )
            for edge in edges
        },
    )


async def test_migration_085_changes_nothing_in_the_graph_each_time_it_runs(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    person = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await person.new(db=db, name="John", height=180)
    await person.save(db=db)
    branch = await create_branch(branch_name="open-branch", db=db)
    car = await Node.init(db=db, schema="TestCar", branch=branch)
    await car.new(db=db, name="volt", nbr_seats=4, is_electric=True, owner=person)
    await car.save(db=db)
    vertices_before, edges_before = await _graph_fingerprint(db=db)
    assert len(vertices_before) > 0
    assert len(edges_before) > 0
    migration = Migration085.init()

    first_run = await migration.execute(migration_input=MigrationInput(db=db))
    first_validation = await migration.validate_migration(db=db)
    fingerprint_after_first_run = await _graph_fingerprint(db=db)
    second_run = await migration.execute(migration_input=MigrationInput(db=db))
    second_validation = await migration.validate_migration(db=db)

    assert [first_run, first_validation, second_run, second_validation] == [MigrationResult()] * 4
    assert fingerprint_after_first_run == (vertices_before, edges_before)
    assert await _graph_fingerprint(db=db) == (vertices_before, edges_before)
    await verify_graph(db=db)
