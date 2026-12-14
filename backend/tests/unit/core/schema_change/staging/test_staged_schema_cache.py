from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaCache, StagedSchemaEntry

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch

BRANCH_NAME = "staged-devices"
OTHER_BRANCH_NAME = "staged-tags"


def entry(schema: SchemaBranch, schema_hash: str, schema_change_id: str) -> StagedSchemaEntry:
    return StagedSchemaEntry(
        schema_hash=schema_hash,
        default_branch_schema_hash="default-hash-1",
        schema_change_id=schema_change_id,
        schema=schema,
    )


def test_cache_keeps_the_last_entry_stored_for_each_branch(equivalence_base_schema: SchemaBranch) -> None:
    cache = StagedSchemaCache()
    first = entry(schema=equivalence_base_schema, schema_hash="hash-1", schema_change_id="change-1")
    replacement = entry(schema=equivalence_base_schema, schema_hash="hash-2", schema_change_id="change-2")
    other_branch = entry(schema=equivalence_base_schema, schema_hash="hash-1", schema_change_id="change-3")

    cache.store(branch=BRANCH_NAME, entry=first)
    cache.store(branch=OTHER_BRANCH_NAME, entry=other_branch)
    cache.store(branch=BRANCH_NAME, entry=replacement)

    assert cache.get(branch=BRANCH_NAME) is replacement
    assert cache.get(branch=OTHER_BRANCH_NAME) is other_branch
    assert cache.get(branch="no-entry") is None


def test_clear_drops_the_entry_of_the_branch_only(equivalence_base_schema: SchemaBranch) -> None:
    cache = StagedSchemaCache()
    other_branch = entry(schema=equivalence_base_schema, schema_hash="hash-1", schema_change_id="change-2")
    cache.store(
        branch=BRANCH_NAME,
        entry=entry(schema=equivalence_base_schema, schema_hash="hash-1", schema_change_id="change-1"),
    )
    cache.store(branch=OTHER_BRANCH_NAME, entry=other_branch)

    cache.clear(branch=BRANCH_NAME)
    cache.clear(branch="no-entry")

    assert cache.get(branch=BRANCH_NAME) is None
    assert cache.get(branch=OTHER_BRANCH_NAME) is other_branch
