from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_BRANCH_MERGE_REFUSED_ERROR,
    SCHEMA_CHANGE_STAGED_PROPOSED_CHANGE_MERGE_REFUSED_ERROR,
    SCHEMA_CHANGE_STAGED_REFUSED_ERROR,
)
from infrahub.exceptions import StagedSchemaChangeRefusedError

if TYPE_CHECKING:
    from infrahub.core.schema_change.protocols import StagedSchemaChangeReader


class StagedSchemaChangeGuard:
    """Refuses a merge of a branch, or a change to its schema unless forced, while a schema change is staged on it."""

    def __init__(self, *, schema_changes: StagedSchemaChangeReader) -> None:
        self.schema_changes = schema_changes

    async def refuse_unless_forced(self, *, branch: str, force: bool) -> None:
        """Refuse the change to the schema of the branch when it holds a staged schema change and is not forced.

        Raises:
            StagedSchemaChangeRefusedError: When the branch holds a staged schema change and `force` is false.

        """
        if force:
            return
        await self._refuse_if_staged(branch=branch, error=SCHEMA_CHANGE_STAGED_REFUSED_ERROR)

    async def refuse_merge(self, *, branch: str, proposed_change_id: str | None) -> None:
        """Refuse the merge of the branch, or of its proposed change when `proposed_change_id` is given, while it holds a staged schema change.

        Raises:
            StagedSchemaChangeRefusedError: When the branch holds a staged schema change.

        """
        if proposed_change_id is None:
            await self.refuse_branch_merge(branch=branch)
        else:
            await self.refuse_proposed_change_merge(branch=branch)

    async def refuse_branch_merge(self, *, branch: str) -> None:
        """Refuse the merge of the branch when it holds a staged schema change.

        Raises:
            StagedSchemaChangeRefusedError: When the branch holds a staged schema change.

        """
        await self._refuse_if_staged(branch=branch, error=SCHEMA_CHANGE_STAGED_BRANCH_MERGE_REFUSED_ERROR)

    async def refuse_proposed_change_merge(self, *, branch: str) -> None:
        """Refuse the merge of a proposed change of the branch when the branch holds a staged schema change.

        Raises:
            StagedSchemaChangeRefusedError: When the branch holds a staged schema change.

        """
        await self._refuse_if_staged(branch=branch, error=SCHEMA_CHANGE_STAGED_PROPOSED_CHANGE_MERGE_REFUSED_ERROR)

    async def _refuse_if_staged(self, *, branch: str, error: str) -> None:
        if await self.schema_changes.get_staged_schema_change(branch=branch) is None:
            return
        raise StagedSchemaChangeRefusedError(input_value=error.format(branch=branch))
