from __future__ import annotations

from typing import TYPE_CHECKING, override

from .protocols import BranchChangesReader

if TYPE_CHECKING:
    from infrahub.core.diff.model.path import EnrichedDiffRoot, EnrichedDiffRootMetadata
    from infrahub.core.diff.repository.repository import DiffRepository


class StoredDiffBranchChangesReader(BranchChangesReader):
    """Reads the changes of a branch from the stored diff of the branch."""

    def __init__(self, *, diff_repository: DiffRepository) -> None:
        self.diff_repository = diff_repository

    @override
    async def read(self, *, diff: EnrichedDiffRootMetadata) -> EnrichedDiffRoot:
        return await self.diff_repository.get_one(diff_branch_name=diff.diff_branch_name, diff_id=diff.uuid)


class NoBranchChangesReader(BranchChangesReader):
    """Reads nothing, for a rebase that sends no event."""

    @override
    async def read(self, *, diff: EnrichedDiffRootMetadata) -> None:
        return None
