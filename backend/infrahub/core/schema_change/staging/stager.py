from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.cancellation import finish_despite_cancellation
from infrahub.core.schema_change.staging.apply_state import describe_running_apply
from infrahub.core.timestamp import Timestamp
from infrahub.events import EventMeta
from infrahub.events.schema_change_action import SchemaChangeStagedEvent
from infrahub.exceptions import (
    SchemaChangeWithoutOperationError,
    StagedImpactNotSubmittedError,
    StagedSchemaChangeApplyUnfinishedError,
)
from infrahub.log import get_logger
from infrahub.worker import WORKER_IDENTITY

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.models import SchemaDiff
    from infrahub.core.schema import SchemaRoot, SchemaWarning
    from infrahub.core.schema.cleared_fields import SchemaFieldClears
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.core.schema_change.protocols import StagedSchemaChangeWriter, StagingCandidateReader
    from infrahub.core.schema_change.repository import StagedSchemaChange
    from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
    from infrahub.core.schema_change.staging.calculation_submitter import StagedImpactCalculationSubmitter
    from infrahub.lock import InfrahubLockRegistry
    from infrahub.services.adapters.event import InfrahubEventService

log = get_logger()


@dataclass(frozen=True)
class StagingCandidate:
    """The branch as stored once the global schema lock is held, and the candidate of the files over its schema."""

    branch: Branch
    candidate: SchemaCandidate
    warnings: list[SchemaWarning]
    """The warnings about the IDs of the files and about the candidate."""


@dataclass(frozen=True)
class SchemaStageResult:
    """The schema change that a staging stored and the task of its calculation, with the diff and warnings of the files."""

    schema_change_id: str | None
    """The ID of the staged schema change; none when the files change nothing on the branch."""

    task_id: str | None
    """The ID of the task that calculates the impact; none when nothing was staged or the calculation did not start."""

    diff: SchemaDiff
    warnings: list[SchemaWarning]


class SchemaChangeStager:
    """Stages the schema change of submitted schema files on a branch, sends its event and submits its calculation.

    A staging is refused while an apply of the staged schema change runs, and after one stopped with its worker.
    """

    def __init__(
        self,
        *,
        lock_registry: InfrahubLockRegistry,
        apply_gate: StagedApplyGate,
        candidate_reader: StagingCandidateReader,
        schema_changes: StagedSchemaChangeWriter,
        event_service: InfrahubEventService,
        submitter: StagedImpactCalculationSubmitter,
    ) -> None:
        self.lock_registry = lock_registry
        self.apply_gate = apply_gate
        self.candidate_reader = candidate_reader
        self.schema_changes = schema_changes
        self.event_service = event_service
        self.submitter = submitter

    async def stage(
        self,
        *,
        branch_name: str,
        schemas: Sequence[SchemaRoot],
        clears: SchemaFieldClears,
        file_clears: Sequence[SchemaFieldClears],
        account_id: str,
        context: InfrahubContext,
        request_id: str,
    ) -> SchemaStageResult:
        """Stage the schema change of the files in place of the one the branch holds, and submit its calculation.

        `clears` is what the files state together and `file_clears` what each file states, in the order of `schemas`.

        Files that change nothing stage nothing. An event that cannot be sent is logged, and the calculation is still
        submitted. A submission that raises leaves the schema change staged; when its impact is set to failed or is no
        longer running, the result has no task. A cancellation of the caller stops none of this: a schema change that
        the database stored always has its event sent and its calculation submitted.

        Raises:
            StagedSchemaChangeApplyUnfinishedError: When an apply of the staged schema change runs, or stopped with
                its worker; nothing is staged.
            SchemaChangeWithoutOperationError: When the files change the schema of the branch but their changes gave
                no operation; nothing is staged.
            BranchStatusError: When the branch does not accept writes once the global schema lock is held.
            SchemaNotValidError: When a `migrate` block refuses the files, or they are not a valid update of the schema
                of the branch.
            SchemaNotFoundError: When a file gives a kind of the branch schema an ID that the branch schema does not
                hold.
            SchemaOperationsRebuildError: When the operations built from the files cannot be applied, or when the
                schema they build differs from the files laid over the branch schema.
            StagedImpactNotSubmittedError: When the submission raised and setting the impact to failed raised too, so
                that it is still running; the schema change stays staged.
            CancelledError: When the caller is cancelled, once the staging ended.

        """
        # An apply holds the global schema lock until it ends, and a stopped one never releases it.
        await self.apply_gate.refuse_unfinished_apply(branch_name=branch_name)
        # The lock is taken and released in the task that survives a cancellation, because the lock belongs to the
        # task that took it.
        return await finish_despite_cancellation(
            self._stage(
                branch_name=branch_name,
                schemas=schemas,
                clears=clears,
                file_clears=file_clears,
                account_id=account_id,
                context=context,
                request_id=request_id,
            ),
            failure_event="schema_stage_failed_after_cancellation",
            branch=branch_name,
        )

    async def _stage(
        self,
        branch_name: str,
        schemas: Sequence[SchemaRoot],
        clears: SchemaFieldClears,
        file_clears: Sequence[SchemaFieldClears],
        account_id: str,
        context: InfrahubContext,
        request_id: str,
    ) -> SchemaStageResult:
        async with self.lock_registry.global_schema_lock():
            branch = await self.candidate_reader.read_branch(branch_name=branch_name)
            # An apply that started while this request waited for the lock is refused before the files are checked.
            await self.apply_gate.refuse_unfinished_apply(branch_name=branch.name)
            reading = await self.candidate_reader.build_candidate(
                branch=branch, schemas=schemas, clears=clears, file_clears=file_clears
            )
            candidate = reading.candidate
            diff = candidate.validation.diff
            if not diff.all:
                return SchemaStageResult(schema_change_id=None, task_id=None, diff=diff, warnings=reading.warnings)
            if not candidate.operations:
                log.error("schema_stage_changes_without_operation", branch=reading.branch.name, diff=diff.all)
                raise SchemaChangeWithoutOperationError(branch_name=reading.branch.name)
            staged = await self.schema_changes.stage_schema_change(
                branch=reading.branch.name, operations=candidate.operations, at=Timestamp(), user_id=account_id
            )
            # An apply starts its application under the global schema lock and the gate above refuses a running one.
            if staged is None:
                raise StagedSchemaChangeApplyUnfinishedError(
                    input_value=describe_running_apply(branch_name=reading.branch.name)
                )

        task_id = await self._announce_and_submit(
            branch=reading.branch, staged=staged, account_id=account_id, context=context, request_id=request_id
        )
        return SchemaStageResult(
            schema_change_id=staged.schema_change_id, task_id=task_id, diff=diff, warnings=reading.warnings
        )

    async def _announce_and_submit(
        self,
        branch: Branch,
        staged: StagedSchemaChange,
        account_id: str,
        context: InfrahubContext,
        request_id: str,
    ) -> str | None:
        await self._send_staged_event(
            branch=branch,
            schema_change_id=staged.schema_change_id,
            account_id=account_id,
            context=context,
            request_id=request_id,
        )
        return await self._submit(branch_name=branch.name, impact_id=staged.impact_id, context=context)

    async def _send_staged_event(
        self, branch: Branch, schema_change_id: str, account_id: str, context: InfrahubContext, request_id: str
    ) -> None:
        event = SchemaChangeStagedEvent(
            branch_name=branch.name,
            schema_change_id=schema_change_id,
            meta=EventMeta(
                initiator_id=WORKER_IDENTITY,
                request_id=request_id,
                account_id=account_id,
                branch=branch,
                context=context.to_event_context(),
            ),
        )
        try:
            await self.event_service.send(event=event)
        # The schema change is stored, so a failed send must not stop its submission, and the message bus, Prefect and
        # the log forwarding behind the send raise their own errors with no common type to catch instead.
        except Exception:
            log.exception("schema_stage_event_not_sent", branch=branch.name, schema_change_id=schema_change_id)

    async def _submit(self, branch_name: str, impact_id: str, context: InfrahubContext) -> str | None:
        try:
            task = await self.submitter.submit(branch_name=branch_name, impact_id=impact_id, context=context)
        except StagedImpactNotSubmittedError as error:
            # An impact left running would report neither a task nor an error, so the request must fail instead.
            if error.is_impact_left_running:
                raise
            return None
        return str(task.id)
