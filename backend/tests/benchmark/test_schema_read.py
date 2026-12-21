"""Benchmark of reading the stored schema of a branch back from the database."""

from collections.abc import Callable
from typing import Any

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import NBR_WARMUP, reset_database

STORED_KINDS = ["SchemaAttribute", "SchemaGeneric", "SchemaNode", "SchemaRelationship"]
READ_KINDS = ["CoreProfile", *STORED_KINDS]
"""The stored kinds, and the profile generic that processing the schema adds."""


@pytest.fixture(scope="module")
async def branch_with_stored_schema(db: InfrahubDatabase) -> Branch:
    """Store the kinds that describe a schema once for the module, so the benchmark measures only the read."""
    branch = await reset_database(db=db)
    schema_branch = registry.schema.get_schema_branch(name=branch.name)
    schema_branch.process()
    await registry.schema.load_schema_to_db(schema=schema_branch, db=db, branch=branch, limit=STORED_KINDS)
    return branch


def test_load_schema_from_db(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    branch_with_stored_schema: Branch,
) -> None:
    kwargs = {"db": db, "branch": branch_with_stored_schema}
    schema = exec_async(registry.schema.load_schema_from_db, **kwargs)
    assert sorted([*schema.node_names, *schema.generic_names]) == READ_KINDS

    for _ in range(NBR_WARMUP):
        exec_async(registry.schema.load_schema_from_db, **kwargs)

    aio_benchmark(registry.schema.load_schema_from_db, **kwargs)
