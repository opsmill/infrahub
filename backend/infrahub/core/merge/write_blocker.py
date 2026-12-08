from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.utils import InfrahubStringEnum

if TYPE_CHECKING:
    from infrahub.services.adapters.cache import InfrahubCache

MERGE_PROTECTED_CACHE_KEY = "merge:protected"

MERGE_BRANCH_CREATE_LOCK_NAME = "merge_branch_create"
"""The distributed shared lock that a merge holds in exclusive mode while it sets its write protection.

Each branch creation holds it in shared mode from its check of the protection to its write of the branch, so
creations do not wait for each other. It is only ever taken as a shared lock.
"""

_SEPARATOR = "::"
_APPLIES_SCHEMA_CHANGES = "schema_changes"
_APPLIES_NO_SCHEMA_CHANGE = "no_schema_change"
_SCHEMA_CHANGE_FLAGS = {_APPLIES_SCHEMA_CHANGES: True, _APPLIES_NO_SCHEMA_CHANGE: False}


class MalformedMergeProtectionError(Exception):
    """Raised when a present merge-protection cache value cannot be parsed."""


class MergeProtectionState(InfrahubStringEnum):
    """State carried by the merge protection cache key.

    These mirror the durable branch statuses that block writes, but they live in the cache layer so
    the write gate can read them with a single lookup without coupling to the full branch-status enum.
    """

    MERGING = "MERGING"
    MERGE_FAILED = "MERGE_FAILED"


@dataclass(frozen=True)
class MergeProtection:
    branch: str
    state: MergeProtectionState
    applies_schema_changes: bool | None = None
    """Whether the merge applies schema changes; `None` for a value that was written without saying so."""


class MergeWriteBlocker:
    """Set, get, and delete the key and value for blocking writes during a merge operation."""

    def __init__(self, cache: InfrahubCache) -> None:
        self.cache = cache

    def _serialize(self, *, branch: str, state: MergeProtectionState, applies_schema_changes: bool | None) -> str:
        value = f"{branch}{_SEPARATOR}{state.value}"
        if applies_schema_changes is None:
            return value
        flag = _APPLIES_SCHEMA_CHANGES if applies_schema_changes else _APPLIES_NO_SCHEMA_CHANGE
        return f"{value}{_SEPARATOR}{flag}"

    def _parse(self, value: str | None) -> MergeProtection | None:
        """Parse a cache value of the form ``"{branch}::{state}"`` or ``"{branch}::{state}::{flag}"``.

        Returns ``None`` only for a genuinely absent value (no merge in progress). A present but
        unparseable value is corruption that must not silently lift the write block, so it raises
        rather than returning ``None``. Branch names cannot contain ``:`` so the separators
        unambiguously split the branch name, the state and the flag.

        Raises:
            MalformedMergeProtectionError: if a present value cannot be parsed.

        """
        if not value:
            return None
        branch, separator, state_and_flag = value.partition(_SEPARATOR)
        if not separator or not branch:
            raise MalformedMergeProtectionError(value)
        raw_state, flag_separator, raw_flag = state_and_flag.partition(_SEPARATOR)
        try:
            state = MergeProtectionState(raw_state)
        except ValueError as exc:
            raise MalformedMergeProtectionError(value) from exc
        applies_schema_changes: bool | None = None
        if flag_separator:
            if raw_flag not in _SCHEMA_CHANGE_FLAGS:
                raise MalformedMergeProtectionError(value)
            applies_schema_changes = _SCHEMA_CHANGE_FLAGS[raw_flag]
        return MergeProtection(branch=branch, state=state, applies_schema_changes=applies_schema_changes)

    async def set(
        self, *, branch: str, state: MergeProtectionState, applies_schema_changes: bool | None = None
    ) -> None:
        """Store the write protection of the merge of `branch`.

        Args:
            applies_schema_changes: Whether the merge applies schema changes; `None` when the writer does not know.

        """
        await self.cache.set(
            key=MERGE_PROTECTED_CACHE_KEY,
            value=self._serialize(branch=branch, state=state, applies_schema_changes=applies_schema_changes),
        )

    async def get(self) -> MergeProtection | None:
        return self._parse(await self.cache.get(key=MERGE_PROTECTED_CACHE_KEY))

    async def delete(self) -> None:
        await self.cache.delete(key=MERGE_PROTECTED_CACHE_KEY)
