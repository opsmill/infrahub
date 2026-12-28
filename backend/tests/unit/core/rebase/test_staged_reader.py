from __future__ import annotations

from infrahub.core.rebase.staged_reader import NoStagedSchemaChangeReader


async def test_no_staged_schema_change_is_read_for_a_branch() -> None:
    assert await NoStagedSchemaChangeReader().get_staged_schema_change(branch="device-serials") is None
