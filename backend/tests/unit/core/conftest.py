import pytest

from infrahub.core.schema import SchemaRoot, internal_schema
from infrahub.core.schema.schema_branch import SchemaBranch
from tests.unit.core.schema_change.helpers import (
    build_base_schema_root,
    build_core_generics_schema_root,
    build_processed_schema,
)


@pytest.fixture(scope="session")
def equivalence_base_schema() -> SchemaBranch:
    """The processed internal schema, core generics and base schema, with an ID on every kind, attribute and relationship.

    The core generics are those that the base kinds need: the whole core schema gives the base kinds the same
    definitions and takes about three times as long to process at each schema change. Built once for the session, so
    no test may change it.
    """
    return build_processed_schema(
        [SchemaRoot(**internal_schema), build_core_generics_schema_root(), build_base_schema_root()]
    )
