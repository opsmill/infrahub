from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_PROPOSED_CHANGE_UPDATE_REFUSED_ERROR,
    SCHEMA_CHANGE_STAGED_REFUSED_ERROR,
)
from infrahub.exceptions import StagedSchemaChangeRefusedError

if TYPE_CHECKING:
    from infrahub.core.schema_change.protocols import StagedSchemaChangeReader


class StagedSchemaChangeGuard:
    """Refuses a merge of a branch, or a change to its schema, while a schema change is staged on it, unless forced."""

    def __init__(self, *, schema_changes: StagedSchemaChangeReader) -> None:
        self.schema_changes = schema_changes

    async def refuse_unless_forced(self, *, branch: str, force: bool) -> None:
        """Refuse the request when the branch holds a staged schema change and the request is not forced.

        Raises:
            StagedSchemaChangeRefusedError: When the branch holds a staged schema change and `force` is false.

        """
        if force:
            return
        await self._refuse_if_staged(branch=branch, error=SCHEMA_CHANGE_STAGED_REFUSED_ERROR)

    async def refuse_proposed_change_update_to_merged(self, *, branch: str) -> None:
        """Refuse the update of a proposed change of the branch to merged when the branch holds a staged schema change.

        The update takes no force, so its refusal names the merge requests that take one.

        Raises:
            StagedSchemaChangeRefusedError: When the branch holds a staged schema change.

        """
        await self._refuse_if_staged(branch=branch, error=SCHEMA_CHANGE_STAGED_PROPOSED_CHANGE_UPDATE_REFUSED_ERROR)

    async def _refuse_if_staged(self, *, branch: str, error: str) -> None:
        if await self.schema_changes.get_staged_schema_change(branch=branch) is None:
            return
        raise StagedSchemaChangeRefusedError(input_value=error.format(branch=branch))
