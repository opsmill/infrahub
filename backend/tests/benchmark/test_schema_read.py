"""Benchmark of reading the stored schema of a branch back from the database."""

from collections.abc import Callable
from typing import Any

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.schema import SchemaRoot
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import NBR_WARMUP, reset_database
from tests.helpers.planner_statistics import refresh_planner_statistics

THING_AND_WIDGET = SchemaRoot(
    generics=[
        {
            "name": "Thing",
            "namespace": "Testing",
            "attributes": [
                {"name": "name", "kind": "Text", "unique": True},
                {"name": "description", "kind": "Text", "optional": True},
            ],
        }
    ],
    nodes=[
        {
            "name": "Widget",
            "namespace": "Testing",
            "inherit_from": ["TestingThing"],
            "attributes": [{"name": "color", "kind": "Text", "optional": True}],
        }
    ],
)
STORED_KINDS = ["SchemaAttribute", "SchemaGeneric", "SchemaNode", "SchemaRelationship", "TestingThing", "TestingWidget"]
READ_KINDS = sorted(["CoreProfile", *STORED_KINDS])
"""The stored kinds, and the profile generic that processing the schema adds."""


@pytest.fixture(scope="module")
async def branch_with_stored_schema(db: InfrahubDatabase) -> Branch:
    """Store a generic, a node that inherits from it and the kinds that describe a schema, once for the module."""
    branch = await reset_database(db=db)
    schema_branch = registry.schema.get_schema_branch(name=branch.name)
    schema_branch.load_schema(schema=THING_AND_WIDGET)
    schema_branch.process()
    await registry.schema.load_schema_to_db(schema=schema_branch, db=db, branch=branch, limit=STORED_KINDS)
    await refresh_planner_statistics(db=db)
    return branch


def test_load_schema_from_db(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    branch_with_stored_schema: Branch,
) -> None:
    kwargs = {"db": db, "branch": branch_with_stored_schema}
    stored = registry.schema.get_schema_branch(name=branch_with_stored_schema.name)
    read = exec_async(registry.schema.load_schema_from_db, **kwargs)
    assert sorted([*read.node_names, *read.generic_names]) == READ_KINDS
    for kind in STORED_KINDS:
        read_kind = read.get(name=kind, duplicate=False)
        stored_kind = stored.get(name=kind, duplicate=False)
        assert (sorted(read_kind.attribute_names), sorted(read_kind.relationship_names)) == (
            sorted(stored_kind.attribute_names),
            sorted(stored_kind.relationship_names),
        )

    for _ in range(NBR_WARMUP):
        exec_async(registry.schema.load_schema_from_db, **kwargs)

    aio_benchmark(registry.schema.load_schema_from_db, **kwargs)
