from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING

from infrahub.core.branch.enums import BranchStatus
from infrahub.utils import InfrahubStringEnum

if TYPE_CHECKING:
    from collections.abc import Mapping

    from infrahub.services.adapters.cache import InfrahubCache

STAGED_APPLY_PROTECTED_CACHE_KEY_PREFIX = "schema_change:apply_protected:"
"""The prefix of the cache key that blocks the writes on a branch while an apply of its staged schema change runs or failed.

The name of the branch follows the prefix.
"""


class MalformedStagedApplyProtectionError(Exception):
    """Raised when a present apply-protection cache value cannot be parsed."""


class StagedApplyProtectionState(InfrahubStringEnum):
    """State carried by the apply protection cache key of a branch.

    These mirror the branch statuses of an apply, but they live in the cache layer so that the write gate reads them
    with one lookup.
    """

    APPLYING = "APPLYING"
    APPLY_FAILED = "APPLY_FAILED"


STAGED_APPLY_PROTECTION_OF_STATUS: Mapping[BranchStatus, StagedApplyProtectionState] = MappingProxyType(
    {
        BranchStatus.APPLYING: StagedApplyProtectionState.APPLYING,
        BranchStatus.APPLY_FAILED: StagedApplyProtectionState.APPLY_FAILED,
    }
)
"""The state of the write block of a branch, by the branch status of an apply; a branch with another status has none."""


def _cache_key(branch: str) -> str:
    return f"{STAGED_APPLY_PROTECTED_CACHE_KEY_PREFIX}{branch}"


class StagedApplyWriteBlocker:
    """Set, get, and delete the key of each branch that blocks its writes while an apply of its staged schema change runs or failed.

    Several branches can apply at the same time, so each branch has a key of its own.
    """

    def __init__(self, cache: InfrahubCache) -> None:
        self.cache = cache

    async def set(self, *, branch: str, state: StagedApplyProtectionState) -> None:
        await self.cache.set(key=_cache_key(branch=branch), value=state.value)

    async def get(self, *, branch: str) -> StagedApplyProtectionState | None:
        """Return the state of the apply protection of the branch, or none when its writes are not blocked by an apply.

        A present but unparseable value must not lift the block, so it raises.

        Raises:
            MalformedStagedApplyProtectionError: When a present value cannot be parsed.

        """
        value = await self.cache.get(key=_cache_key(branch=branch))
        if not value:
            return None
        try:
            return StagedApplyProtectionState(value)
        except ValueError as exc:
            raise MalformedStagedApplyProtectionError(value) from exc

    async def delete(self, *, branch: str) -> None:
        await self.cache.delete(key=_cache_key(branch=branch))

    async def list_protected_branches(self) -> list[str]:
        """Return the name of each branch whose writes an apply protection key blocks, whatever its value."""
        keys = await self.cache.list_keys(filter_pattern=f"{STAGED_APPLY_PROTECTED_CACHE_KEY_PREFIX}*")
        return sorted(key.removeprefix(STAGED_APPLY_PROTECTED_CACHE_KEY_PREFIX) for key in keys)
