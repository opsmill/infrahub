from __future__ import annotations

import re

from infrahub.core.migrations.graph import get_migration_by_number
from infrahub.database import InfrahubDatabase

ANSI_STYLE = re.compile(r"\x1b\[[0-9;]*m")
LOG_TIMES = re.compile(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\]", re.MULTILINE)

PENDING_MIGRATION = get_migration_by_number(1)


class CloseRecordingDatabase(InfrahubDatabase):
    closed = False

    async def close(self) -> None:
        self.closed = True
        await super().close()


def printed_words(printed: str) -> str:
    """Return the console output with the log times, the styling and the line wrapping removed."""
    return " ".join(LOG_TIMES.sub("", ANSI_STYLE.sub("", printed)).split())
