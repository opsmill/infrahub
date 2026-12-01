from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

import pytest

from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from tests.unit.core.schema_change.cause_matrix_cases import CAUSE_MATRIX_PAIRS, MATRIX_CONTEXTS, CauseMatrixPair

if TYPE_CHECKING:
    from infrahub.core.schema_change.candidate import SchemaCandidate


class ItemType(StrEnum):
    MIGRATION = "migration"
    VALIDATION = "validation"


@dataclass(frozen=True)
class ItemWithoutCause:
    item_type: ItemType
    name: str
    schema_path: str


def find_items_without_cause(candidate: SchemaCandidate) -> list[ItemWithoutCause]:
    """Return the migrations, then the validations, of a candidate that no operation of its schema change caused."""
    return [
        *(
            ItemWithoutCause(
                item_type=ItemType.MIGRATION, name=migration.migration_name, schema_path=migration.path.get_path()
            )
            for migration in candidate.validation.migrations
            if not migration.causes
        ),
        *(
            ItemWithoutCause(
                item_type=ItemType.VALIDATION, name=constraint.constraint_name, schema_path=constraint.path.get_path()
            )
            for constraint in candidate.validation.constraints
            if not constraint.causes
        ),
    ]


@pytest.fixture(scope="session")
def cause_matrix_base_schemas() -> dict[str, SchemaBranch]:
    """The processed internal and core schema with the kinds of one context, with IDs, by context name.

    Built once for the session, so no test may change them.
    """
    base_schemas: dict[str, SchemaBranch] = {}
    for context in MATRIX_CONTEXTS:
        schema = SchemaBranch(cache={}, name="main")
        for schema_root in (SchemaRoot(**internal_schema), SchemaRoot(**core_models)):
            schema_root.generate_uuid()
            schema.load_schema(schema=schema_root)
        schema.load_schema(schema=context.schema_file())
        schema.process()
        base_schemas[context.name] = schema
    return base_schemas


@pytest.mark.parametrize("pair", [pytest.param(pair, id=pair.name) for pair in CAUSE_MATRIX_PAIRS])
def test_every_migration_and_validation_of_a_schema_change_has_a_cause(
    pair: CauseMatrixPair, cause_matrix_base_schemas: dict[str, SchemaBranch]
) -> None:
    base_schema = cause_matrix_base_schemas[pair.context.name]

    candidate = build_schema_candidate_builder().from_schema_root(
        branch_schema=base_schema, schema_root=pair.schema_file(), default_branch_schema=base_schema
    )

    assert len(candidate.operations) > 0, "the change of the case gives no operation in this context"
    assert find_items_without_cause(candidate) == []
