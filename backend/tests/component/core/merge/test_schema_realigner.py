from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.merge.schema_realigner import DestinationSchemaRealigner
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.registry import registry
from tests.helpers.schema.wheeled_car import CAR_ONLY_SCHEMA
from tests.helpers.schema_load import load_schema_on_branch

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


async def test_realign_keeps_the_metadata_when_the_stored_hash_describes_the_stored_schema(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_schema_db: None,
) -> None:
    """A stored hash that already describes the stored schema was not written by the merge, so it is kept."""
    await load_schema_on_branch(db=db, branch=default_branch, schema=CAR_ONLY_SCHEMA)
    stored_before = await Branch.get_by_name(db=db, name=default_branch.name)

    realigned = await DestinationSchemaRealigner(
        db=db, schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema)
    ).realign(branch_name=default_branch.name, captured_schema_changed_at="2000-01-01T00:00:00.000000Z")

    stored_after = await Branch.get_by_name(db=db, name=default_branch.name)
    assert stored_after.schema_hash == stored_before.schema_hash
    assert stored_after.schema_changed_at == stored_before.schema_changed_at
    assert realigned.branch.schema_changed_at == stored_before.schema_changed_at
    assert realigned.schema.get_hash_full() == stored_before.schema_hash
