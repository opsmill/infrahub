from __future__ import annotations

from typing import override

from infrahub.core.schema_change.protocols import StagedSchemaChangeReader


class NoStagedSchemaChangeReader(StagedSchemaChangeReader):
    """Reads nothing, for a rebase, which a schema change that is staged on the branch does not refuse."""

    @override
    async def get_staged_schema_change(self, *, branch: str) -> None:
        return None
