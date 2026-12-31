import asyncio
from collections.abc import Awaitable, Coroutine, Sequence
from typing import Any

import anyio
from infrahub_sdk.protocols import CoreValidator

from infrahub.context import InfrahubContext
from infrahub.core.constants import ValidatorConclusion, ValidatorState
from infrahub.core.timestamp import Timestamp
from infrahub.log import get_logger
from infrahub.services.adapters.event import InfrahubEventService
from infrahub.validators.events import send_failed_validator, send_passed_validator

# Together below Docker's default 10-second stop timeout, so a stopping worker ends the validation before it is killed.
CHECK_RUN_DRAIN_TIMEOUT_SECONDS = 5
CHECK_RUN_STOP_TIMEOUT_SECONDS = 2


async def run_checks_and_update_validator(
    checks: Sequence[Awaitable[ValidatorConclusion]],
    validator: CoreValidator,
    context: InfrahubContext,
    event_service: InfrahubEventService,
    proposed_change_id: str,
) -> None:
    """Execute a list of checks coroutines, and set validator fields accordingly.

    Tasks are retrieved by completion order so as soon as we detect a failing check,
    we set validator conclusion to failure. A check that raises counts as a failing check.
    """
    await _start_validator(validator=validator)
    await _complete_validator_from_checks(
        checks=checks,
        validator=validator,
        context=context,
        event_service=event_service,
        proposed_change_id=proposed_change_id,
    )


async def _start_validator(validator: CoreValidator) -> None:
    validator.state.value = ValidatorState.IN_PROGRESS.value
    validator.started_at.value = Timestamp().to_string()
    validator.completed_at.value = ""
    await validator.save()


async def _complete_validator_from_checks(
    checks: Sequence[Awaitable[ValidatorConclusion]],
    validator: CoreValidator,
    context: InfrahubContext,
    event_service: InfrahubEventService,
    proposed_change_id: str,
) -> None:
    event_context = context.to_event_context()
    failed_early = False

    for earliest_task in asyncio.as_completed(checks):
        # One check run that fails or times out must fail the validator, not leave it in progress.
        try:
            result = await earliest_task
        except Exception:  # noqa: BLE001
            get_logger().exception("A check run failed", validator_id=validator.id)
            result = ValidatorConclusion.FAILURE
        if validator.conclusion.value != ValidatorConclusion.FAILURE.value and result == ValidatorConclusion.FAILURE:
            validator.conclusion.value = ValidatorConclusion.FAILURE.value
            failed_early = True
            await validator.save()
            await send_failed_validator(
                event_service=event_service,
                validator=validator,
                proposed_change_id=proposed_change_id,
                context=event_context,
            )
            # Continue to iterate to wait for the end of all checks

    validator.state.value = ValidatorState.COMPLETED.value
    validator.completed_at.value = Timestamp().to_string()
    if validator.conclusion.value != ValidatorConclusion.FAILURE.value:
        validator.conclusion.value = ValidatorConclusion.SUCCESS.value

    await validator.save()

    if not failed_early:
        if validator.conclusion.value == ValidatorConclusion.SUCCESS.value:
            await send_passed_validator(
                event_service=event_service,
                validator=validator,
                proposed_change_id=proposed_change_id,
                context=event_context,
            )
        else:
            await send_failed_validator(
                event_service=event_service,
                validator=validator,
                proposed_change_id=proposed_change_id,
                context=event_context,
            )


async def complete_validator_as_failed(
    validator: CoreValidator,
    context: InfrahubContext,
    event_service: InfrahubEventService,
    proposed_change_id: str,
) -> None:
    """Set the validator to completed with a failed conclusion and send the event of a failed validator."""
    validator.state.value = ValidatorState.COMPLETED.value
    validator.completed_at.value = Timestamp().to_string()
    validator.conclusion.value = ValidatorConclusion.FAILURE.value
    await validator.save()
    await send_failed_validator(
        event_service=event_service,
        validator=validator,
        proposed_change_id=proposed_change_id,
        context=context.to_event_context(),
    )


async def run_checks_until_drained(
    checks: list[Coroutine[Any, None, ValidatorConclusion]],
    validator: CoreValidator,
    context: InfrahubContext,
    event_service: InfrahubEventService,
    proposed_change_id: str,
    keeps_failure: bool = False,
) -> None:
    """Run the checks and update the validator, and when cancelled, wait for the checks to stop before raising.

    ``keeps_failure`` means a failed result that these checks do not run remains, so the validator completes as failed
    whatever these checks report.

    A caller that holds a lock over the validator keeps it during these bounded waits; a check run that a worker has
    already started is not cancelled and can still write after them.
    """
    if keeps_failure:
        validator.conclusion.value = ValidatorConclusion.FAILURE.value
    try:
        await _start_validator(validator=validator)
    except BaseException:
        # The checks have not started, so closing them keeps an error or a cancellation here from leaving them unawaited.
        for check in checks:
            check.close()
        raise
    tasks = [asyncio.create_task(check) for check in checks]

    async def run_and_drain() -> None:
        try:
            await _complete_validator_from_checks(
                event_service=event_service,
                checks=tasks,
                validator=validator,
                proposed_change_id=proposed_change_id,
                context=context,
            )
        finally:
            await asyncio.gather(*tasks, return_exceptions=True)

    check_run = asyncio.create_task(run_and_drain())
    await wait_for_check_run(
        check_run=check_run,
        checks=tasks,
        drain_timeout_seconds=CHECK_RUN_DRAIN_TIMEOUT_SECONDS,
        stop_timeout_seconds=CHECK_RUN_STOP_TIMEOUT_SECONDS,
    )


async def wait_for_check_run(
    check_run: asyncio.Task[None],
    checks: list[asyncio.Task[ValidatorConclusion]],
    drain_timeout_seconds: float,
    stop_timeout_seconds: float,
) -> None:
    try:
        await asyncio.shield(check_run)
    except asyncio.CancelledError:
        if check_run.cancelled():
            raise
        # Waiting for the submitted checks makes it less likely that a replacement run finds one still writing, and the
        # shield keeps a cancellation that is delivered again on every loop pass from cutting these waits short.
        with anyio.CancelScope(shield=True):
            with anyio.move_on_after(drain_timeout_seconds):
                await asyncio.wait([check_run])
            if not check_run.done():
                for task in (check_run, *checks):
                    task.cancel()
                with anyio.move_on_after(stop_timeout_seconds):
                    await asyncio.wait([check_run, *checks])
        raise
