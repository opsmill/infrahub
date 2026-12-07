import re
from dataclasses import dataclass

import pytest

from infrahub.core.merge.write_blocker import (
    MERGE_PROTECTED_CACHE_KEY,
    MalformedMergeProtectionError,
    MergeProtection,
    MergeProtectionState,
    MergeWriteBlocker,
)
from tests.adapters.cache import MemoryCache


@dataclass
class ParseCase:
    name: str
    value: str | None
    expected: MergeProtection | None


PARSE_CASES = [
    ParseCase(
        name="merging",
        value="feature-branch::MERGING",
        expected=MergeProtection(branch="feature-branch", state=MergeProtectionState.MERGING),
    ),
    ParseCase(
        name="merge_failed",
        value="feature-branch::MERGE_FAILED",
        expected=MergeProtection(branch="feature-branch", state=MergeProtectionState.MERGE_FAILED),
    ),
    ParseCase(
        name="merging_with_schema_changes",
        value="feature-branch::MERGING::schema_changes",
        expected=MergeProtection(
            branch="feature-branch", state=MergeProtectionState.MERGING, applies_schema_changes=True
        ),
    ),
    ParseCase(
        name="merging_with_no_schema_change",
        value="feature-branch::MERGING::no_schema_change",
        expected=MergeProtection(
            branch="feature-branch", state=MergeProtectionState.MERGING, applies_schema_changes=False
        ),
    ),
    ParseCase(name="none", value=None, expected=None),
    ParseCase(name="empty", value="", expected=None),
]


@dataclass
class MalformedCase:
    name: str
    value: str


# A present-but-unparseable value must fail closed (raise) rather than read as "no merge in
# progress", which would lift the write block while a merge is still underway.
MALFORMED_CASES = [
    MalformedCase(name="no_separator", value="feature-branch"),
    MalformedCase(name="unknown_state", value="feature-branch::BOGUS"),
    MalformedCase(name="missing_branch", value="::MERGING"),
    MalformedCase(name="unknown_flag", value="feature-branch::MERGING::BOGUS"),
    MalformedCase(name="empty_flag", value="feature-branch::MERGING::"),
    MalformedCase(name="value_after_the_flag", value="feature-branch::MERGING::schema_changes::more"),
]


@pytest.mark.parametrize("case", PARSE_CASES, ids=[c.name for c in PARSE_CASES])
async def test_get_parses_cache_value(case: ParseCase) -> None:
    cache = MemoryCache()
    if case.value is not None:
        cache.storage[MERGE_PROTECTED_CACHE_KEY] = case.value
    assert await MergeWriteBlocker(cache=cache).get() == case.expected


@pytest.mark.parametrize("case", MALFORMED_CASES, ids=[c.name for c in MALFORMED_CASES])
async def test_get_fails_closed_on_malformed_value(case: MalformedCase) -> None:
    cache = MemoryCache()
    await cache.set(MERGE_PROTECTED_CACHE_KEY, case.value)
    with pytest.raises(MalformedMergeProtectionError, match=re.escape(case.value)):
        await MergeWriteBlocker(cache=cache).get()


async def test_set_writes_expected_value() -> None:
    cache = MemoryCache()
    await MergeWriteBlocker(cache=cache).set(branch="my-branch", state=MergeProtectionState.MERGE_FAILED)
    assert cache.storage[MERGE_PROTECTED_CACHE_KEY] == "my-branch::MERGE_FAILED"


@pytest.mark.parametrize(
    ("applies_schema_changes", "expected"),
    [(True, "my-branch::MERGING::schema_changes"), (False, "my-branch::MERGING::no_schema_change")],
)
async def test_set_writes_whether_the_merge_applies_schema_changes(applies_schema_changes: bool, expected: str) -> None:
    cache = MemoryCache()
    await MergeWriteBlocker(cache=cache).set(
        branch="my-branch", state=MergeProtectionState.MERGING, applies_schema_changes=applies_schema_changes
    )
    assert cache.storage[MERGE_PROTECTED_CACHE_KEY] == expected


async def test_set_get_delete_round_trip() -> None:
    blocker = MergeWriteBlocker(cache=MemoryCache())
    assert await blocker.get() is None

    await blocker.set(branch="feature-branch", state=MergeProtectionState.MERGING)
    assert await blocker.get() == MergeProtection(branch="feature-branch", state=MergeProtectionState.MERGING)

    await blocker.set(branch="feature-branch", state=MergeProtectionState.MERGE_FAILED)
    assert await blocker.get() == MergeProtection(branch="feature-branch", state=MergeProtectionState.MERGE_FAILED)

    await blocker.delete()
    assert await blocker.get() is None
