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


@dataclass(frozen=True)
class ParseCase:
    name: str
    value: str | None
    expected: MergeProtection | None


PARSE_CASES: list[ParseCase] = [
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
    ParseCase(name="none", value=None, expected=None),
    ParseCase(name="empty", value="", expected=None),
]


@dataclass(frozen=True)
class MalformedCase:
    name: str
    value: str


# A present-but-unparseable value must fail closed (raise) rather than read as "no merge in
# progress", which would lift the write block while a merge is still underway.
MALFORMED_CASES: list[MalformedCase] = [
    MalformedCase(name="no_separator", value="feature-branch"),
    MalformedCase(name="unknown_state", value="feature-branch::BOGUS"),
    MalformedCase(name="missing_branch", value="::MERGING"),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in PARSE_CASES])
async def test_get_parses_cache_value(case: ParseCase) -> None:
    cache = MemoryCache()
    if case.value is not None:
        cache.storage[MERGE_PROTECTED_CACHE_KEY] = case.value
    assert await MergeWriteBlocker(cache=cache).get() == case.expected


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in MALFORMED_CASES])
async def test_get_fails_closed_on_malformed_value(case: MalformedCase) -> None:
    cache = MemoryCache()
    await cache.set(MERGE_PROTECTED_CACHE_KEY, case.value)
    with pytest.raises(MalformedMergeProtectionError, match=re.escape(case.value)):
        await MergeWriteBlocker(cache=cache).get()


async def test_set_writes_expected_value() -> None:
    cache = MemoryCache()
    await MergeWriteBlocker(cache=cache).set(branch="my-branch", state=MergeProtectionState.MERGE_FAILED)
    assert cache.storage[MERGE_PROTECTED_CACHE_KEY] == "my-branch::MERGE_FAILED"


async def test_set_get_delete_round_trip() -> None:
    blocker = MergeWriteBlocker(cache=MemoryCache())
    assert await blocker.get() is None

    await blocker.set(branch="feature-branch", state=MergeProtectionState.MERGING)
    assert await blocker.get() == MergeProtection(branch="feature-branch", state=MergeProtectionState.MERGING)

    await blocker.set(branch="feature-branch", state=MergeProtectionState.MERGE_FAILED)
    assert await blocker.get() == MergeProtection(branch="feature-branch", state=MergeProtectionState.MERGE_FAILED)

    await blocker.delete()
    assert await blocker.get() is None
