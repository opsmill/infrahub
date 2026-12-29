from __future__ import annotations

from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaCache
from tests.helpers.schema_change import build_staged_schema_entry

BRANCH_NAME = "staged-devices"
OTHER_BRANCH_NAME = "staged-tags"


def test_cache_keeps_the_last_entry_stored_for_each_branch() -> None:
    cache = StagedSchemaCache()
    first = build_staged_schema_entry(branch_name=BRANCH_NAME)
    replacement = build_staged_schema_entry(branch_name=BRANCH_NAME)
    other_branch = build_staged_schema_entry(branch_name=OTHER_BRANCH_NAME)

    cache.store(branch=BRANCH_NAME, entry=first)
    cache.store(branch=OTHER_BRANCH_NAME, entry=other_branch)
    cache.store(branch=BRANCH_NAME, entry=replacement)

    assert cache.get(branch=BRANCH_NAME) is replacement
    assert cache.get(branch=OTHER_BRANCH_NAME) is other_branch
    assert cache.get(branch="no-entry") is None


def test_clear_drops_the_entry_of_the_branch_only() -> None:
    cache = StagedSchemaCache()
    other_branch = build_staged_schema_entry(branch_name=OTHER_BRANCH_NAME)
    cache.store(branch=BRANCH_NAME, entry=build_staged_schema_entry(branch_name=BRANCH_NAME))
    cache.store(branch=OTHER_BRANCH_NAME, entry=other_branch)

    cache.clear(branch=BRANCH_NAME)
    cache.clear(branch="no-entry")

    assert cache.get(branch=BRANCH_NAME) is None
    assert cache.get(branch=OTHER_BRANCH_NAME) is other_branch
