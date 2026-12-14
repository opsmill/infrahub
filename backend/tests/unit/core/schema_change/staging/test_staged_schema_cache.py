from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema_change.applier import SchemaChangeApplier
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.schema_processor import SchemaBranchProcessor
from infrahub.core.schema_change.staging.staged_schema_cache import (
    StagedSchemaCache,
    StagedSchemaEntry,
    get_staged_schema_cache,
)
from tests.constants import TestKind

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch

BRANCH_NAME = "staged-devices"
OTHER_BRANCH_NAME = "staged-tags"
ADD_SERIAL = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_ADD,
    kind=TestKind.DEVICE,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="serial",
    value={"name": "serial", "kind": "Text", "optional": True, "label": "Serial"},
)


def entry(schema: SchemaBranch, schema_hash: str, schema_change_id: str) -> StagedSchemaEntry:
    return StagedSchemaEntry(schema_hash=schema_hash, schema_change_id=schema_change_id, schema=schema)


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


def test_the_cache_of_the_process_is_the_same_on_each_call() -> None:
    cache = get_staged_schema_cache()

    assert isinstance(cache, StagedSchemaCache)
    assert get_staged_schema_cache() is cache


def test_staged_schema_built_on_a_copy_with_its_own_cache_reads_every_kind_after_the_registry_purges_its_cache(
    equivalence_base_schema: SchemaBranch,
) -> None:
    manager = SchemaManager()
    branch_schema = manager.get_schema_branch(name=BRANCH_NAME)
    branch_schema.update(equivalence_base_schema)
    manager.set_schema_branch(name=BRANCH_NAME, schema=branch_schema)
    applier = SchemaChangeApplier(processor=SchemaBranchProcessor())
    staged_schema = applier.apply(
        target_schema=branch_schema.duplicate_with_own_cache(name=BRANCH_NAME),
        operations=[ADD_SERIAL],
        default_branch_schema=branch_schema,
    ).schema
    cache = StagedSchemaCache()
    cache.store(
        branch=BRANCH_NAME, entry=entry(schema=staged_schema, schema_hash="hash-1", schema_change_id="change-1")
    )

    assert manager.purge_inactive_branches(active_branches=[BRANCH_NAME]) == []

    cached = cache.get(branch=BRANCH_NAME)
    assert cached is not None
    kinds = {name: cached.schema.get(name=name, duplicate=False) for name in cached.schema.all_names}
    assert sorted(kinds) == sorted(equivalence_base_schema.all_names)
    assert kinds[TestKind.DEVICE].get_attribute(name="serial").label == "Serial"
    assert branch_schema.get(name=TestKind.DEVICE, duplicate=False).get_attribute_or_none(name="serial") is None
