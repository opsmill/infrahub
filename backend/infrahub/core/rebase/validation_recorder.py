from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, override

from infrahub.core.merge.schema_gate import GateValidationRecorder
from infrahub.core.schema_change.record_errors import MERGE_RECORD_ERRORS
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Iterable

    from infrahub.core.schema_change.before_merge.models import BeforeMergeReading, BeforeMergeValidation
    from infrahub.core.schema_change.merge_application_repository import CreatedMergeApplication
    from infrahub.core.schema_change.protocols import MergeApplicationStore
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome

log = get_logger()


class RebaseValidationRecorder(GateValidationRecorder):
    """Stores what the validations of a rebase found in its application, whether they accept the rebase or refuse it."""

    def __init__(self, records: MergeApplicationStore) -> None:
        self.records = records

    @override
    async def record(
        self,
        *,
        reading: BeforeMergeReading,
        validation: BeforeMergeValidation,
        application: CreatedMergeApplication | None,
        user_id: str,
    ) -> bool:
        """Store the outcomes of each step under the step, and the outcomes of the data under the application."""
        if application is None:
            return False
        try:
            await self.records.create_step_validation_records(
                validations={
                    step_id: self._without_error_texts(step.validations)
                    for step_id, step in zip(application.step_ids, validation.steps, strict=True)
                }
            )
            await self.records.create_final_validation_records(
                application_id=application.application_id,
                validations=self._without_error_texts(validation.data_validations),
            )
        except MERGE_RECORD_ERRORS:
            log.exception(
                "rebase.validations_not_stored",
                branch=reading.branch.name,
                application_id=application.application_id,
            )
            return False
        return True

    def _without_error_texts(self, outcomes: Iterable[ValidationOutcome]) -> list[ValidationOutcome]:
        # The text of an error can hold a message of the database, which a user must not read.
        return [replace(outcome, error=None) for outcome in outcomes]
