from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_REFUSED_ERROR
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
        if await self.schema_changes.get_staged_schema_change(branch=branch) is None:
            return
        raise StagedSchemaChangeRefusedError(input_value=SCHEMA_CHANGE_STAGED_REFUSED_ERROR.format(branch=branch))
