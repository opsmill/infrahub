from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, override

from tests.unit.core.schema_change.replay.helpers import RecordingMigrationValidator

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.validators.models.validate_migration import (
        SchemaValidateMigrationData,
        SchemaValidatorPathResponseData,
    )


class ConcurrencyRecordingMigrationValidator(RecordingMigrationValidator):
    """A migration validator that keeps each message, and the highest number of validations that ran at the same time."""

    def __init__(self, *, responses: Sequence[SchemaValidatorPathResponseData] = ()) -> None:
        super().__init__(responses=responses)
        self.nbr_running = 0
        self.max_running = 0

    @override
    async def validate(self, *, message: SchemaValidateMigrationData) -> list[SchemaValidatorPathResponseData]:
        self.nbr_running += 1
        self.max_running = max(self.max_running, self.nbr_running)
        try:
            # Gives the loop to the validations that wait to start, so that those that no bound holds back start now.
            await asyncio.sleep(0)
            return await super().validate(message=message)
        finally:
            self.nbr_running -= 1
