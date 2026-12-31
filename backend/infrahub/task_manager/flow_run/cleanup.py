from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from http import HTTPStatus
from typing import TYPE_CHECKING, assert_never

import httpx
from prefect.exceptions import PrefectHTTPStatusError
from pydantic import BaseModel, ValidationError

from infrahub.exceptions import Error
from infrahub.prefect_server.task_history_models import (
    CleanupJob,
    CleanupJobState,
    CleanupRequest,
    CleanupRewrite,
    TaskHistorySize,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from datetime import date

    from prefect.client.orchestration import PrefectClient

CLEANUP_PATH = "/infrahub/task-history/cleanup"
SIZE_PATH = "/infrahub/task-history/size"
POLL_INTERVAL = timedelta(seconds=2)
# Long enough to wait out a cleanup another task manager runs on a large task history, short enough to end a stuck loop.
GIVE_UP_AFTER = timedelta(hours=3)
# A proxy in front of a restarting task manager answers with these instead of failing the connection.
UNREACHABLE_STATUSES = frozenset({HTTPStatus.BAD_GATEWAY, HTTPStatus.SERVICE_UNAVAILABLE, HTTPStatus.GATEWAY_TIMEOUT})


class CleanupWait(StrEnum):
    """Why there is no cleanup to follow, so that the start is posted again after a wait."""

    RUNNING_ELSEWHERE = "running_elsewhere"
    UNKNOWN = "unknown"
    UNREACHABLE = "unreachable"

    @property
    def reason(self) -> str:
        match self:
            case CleanupWait.RUNNING_ELSEWHERE:
                reason = "another cleanup holds the lock"
            case CleanupWait.UNKNOWN:
                reason = (
                    "the task manager that answered does not hold the cleanup, "
                    "which another task manager may run or a restart ended"
                )
            case CleanupWait.UNREACHABLE:
                reason = "the task manager could not be reached"
            case _:
                assert_never(self)
        return reason


@dataclass(frozen=True)
class FollowedCleanup:
    """The cleanup the client follows, with the cleanups the task manager lost while the client followed them."""

    job: CleanupJob
    lost_deleted_runs: tuple[int, ...]
    """The runs each lost cleanup had deleted when the client last saw it, which may be fewer than it deleted."""

    @property
    def deleted_runs(self) -> int:
        return self.job.deleted_runs + sum(self.lost_deleted_runs)

    @property
    def counts_lost_cleanups(self) -> bool:
        return bool(self.lost_deleted_runs)


class TaskHistoryCleanupError(Error):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(self.message)


class TaskHistoryCleanupFailedError(TaskHistoryCleanupError):
    """A cleanup that ended failed in the task manager.

    It carries the cleanup as it ended, which holds what it and the cleanups lost before it had done.
    """

    def __init__(self, cleanup: FollowedCleanup) -> None:
        self.cleanup = cleanup
        super().__init__(message=cleanup.job.error or f"The cleanup {cleanup.job.id} failed")


class _ConfirmationRequiredError(TaskHistoryCleanupError):
    """The task manager needs explicit confirmation before applying a shorter retention."""


class _ErrorAnswer(BaseModel):
    detail: str


async def run_task_history_cleanup(
    client: PrefectClient,
    rewrite: CleanupRewrite,
    on_progress: Callable[[FollowedCleanup], None],
    on_wait: Callable[[CleanupWait], None],
    poll_interval: timedelta = POLL_INTERVAL,
    give_up_after: timedelta = GIVE_UP_AFTER,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    days_to_keep: int | None = None,
    confirm: Callable[[str], bool] | None = None,
) -> FollowedCleanup | None:
    """Run a task history cleanup in the task manager to its end, or return None when the task manager does not provide it.

    Only a cleanup with the same retention can be followed. A shorter retention needs confirmation from the
    caller before the server starts the job. The event loop is blocked while `confirm` runs. The task manager
    raises the rewrite to the one asked for when that is stronger. The client waits and retries if another cleanup
    holds the lock, the task manager loses the job or it becomes unreachable after answering, including through a
    proxy that answers 502, 503 or 504. Committed deletes remain in effect. The last known count for each lost job
    is included in the next cleanup's total.
    Report progress when the day or the number of deleted runs changes. Report a wait when it starts,
    when its reason changes, and when it resumes after the task manager returned a job.

    Raises:
        TaskHistoryCleanupFailedError: When the cleanup fails in the task manager.
        _ConfirmationRequiredError: When the task manager requests confirmation unexpectedly or no callback was given.
        TaskHistoryCleanupError: When the task manager refuses the cleanup, with its reason, shows no cleanup for
            `give_up_after`, naming the reason of the last wait, or answers a start or a read with a body that holds
            no cleanup.
        httpx.TransportError: When the task manager cannot be reached to start the cleanup.
        PrefectHTTPStatusError: When the task manager answers with an error other than 403, 404, 409 or a 428 on
            start, except a 502, 503 or 504 once it answered.

    """
    body = CleanupRequest(rewrite=rewrite, days_to_keep=days_to_keep)
    job: CleanupJob | None = None
    deleted_by_job: dict[str, int] = {}
    answered = False
    reported: tuple[date | None, int] | None = None
    waiting: CleanupWait | None = None
    last_seen = clock()
    while True:
        request = (
            client._client.post(CLEANUP_PATH, json=body.model_dump(mode="json", exclude_none=True, exclude_unset=True))
            if (posted := job is None)
            else client._client.get(f"{CLEANUP_PATH}/{job.id}")
        )
        try:
            answer = await _answer(request=request, posted=posted)
        except _ConfirmationRequiredError as exc:
            if days_to_keep is None or body.confirm_shorter_retention or confirm is None:
                raise
            if not confirm(exc.message):
                raise TaskHistoryCleanupError(
                    message="Shorter retention was not confirmed, so this command started no cleanup"
                ) from exc
            body.confirm_shorter_retention = True
            # The task manager answered. A lost response to the confirmed start may leave a running cleanup.
            answered = True
            last_seen = clock()
            continue
        except (httpx.TransportError, PrefectHTTPStatusError) as exc:
            unreachable = isinstance(exc, httpx.TransportError) or exc.response.status_code in UNREACHABLE_STATUSES
            # Unreachable after it answered is a restart, which loses the cleanup as an unknown one does.
            if not answered or not unreachable:
                raise
            answer = CleanupWait.UNREACHABLE
        answered = True
        if answer is None:
            return None

        if isinstance(answer, CleanupJob):
            job, last_seen, waiting = answer, clock(), None
            deleted_by_job[job.id] = job.deleted_runs
            followed = FollowedCleanup(
                job=job, lost_deleted_runs=tuple(runs for job_id, runs in deleted_by_job.items() if job_id != job.id)
            )
            if job.state is CleanupJobState.COMPLETED:
                return followed
            if job.state is CleanupJobState.FAILED:
                raise TaskHistoryCleanupFailedError(cleanup=followed)
            progress = (job.current_day, followed.deleted_runs)
            if job.current_day is not None and progress != reported:
                on_progress(followed)
                reported = progress
        else:
            job = None
            if answer is not waiting:
                on_wait(answer)
                waiting = answer
            if clock() - last_seen >= give_up_after.total_seconds():
                raise TaskHistoryCleanupError(
                    message=f"Gave up after {_duration(give_up_after)} without a cleanup to follow, when {answer.reason}"
                )
        await sleep(poll_interval.total_seconds())


async def read_task_history_size(client: PrefectClient) -> TaskHistorySize:
    """Return the disk space of the task history tables, unmeasured on SQLite, and how many runs are older than the retention.

    The answer also says why old task runs are not deleted when Prefect's vacuum switch keeps them.

    Raises:
        httpx.HTTPError: When the task manager cannot be reached or answers with an error, such as 404 without the route.
        pydantic.ValidationError: When the answer does not hold every field of the size, such as the count of old runs.

    """
    response = await client._client.get(SIZE_PATH)
    return TaskHistorySize.model_validate_json(response.content)


async def _answer(request: Awaitable[httpx.Response], posted: bool) -> CleanupJob | CleanupWait | None:
    """Return the cleanup in the task manager's answer, why it holds none, or None when it does not provide the cleanup.

    Raises:
        _ConfirmationRequiredError: When the task manager asks for confirmation of a shorter retention.
        TaskHistoryCleanupError: When the task manager refuses the cleanup, with its reason, or answers with a body
            that holds no cleanup.
        PrefectHTTPStatusError: When the task manager answers with an error other than 403, 404, 409 or a 428 on start.

    """
    try:
        response = await request
    except PrefectHTTPStatusError as exc:
        match exc.response.status_code:
            case HTTPStatus.FORBIDDEN:
                raise TaskHistoryCleanupError(message=_refusal(response=exc.response)) from exc
            case HTTPStatus.PRECONDITION_REQUIRED if posted:
                try:
                    prompt = _ErrorAnswer.model_validate_json(exc.response.content).detail
                except ValidationError:
                    raise TaskHistoryCleanupError(message="The task manager returned no confirmation prompt.") from exc
                raise _ConfirmationRequiredError(message=prompt) from exc
            case HTTPStatus.CONFLICT:
                return CleanupWait.RUNNING_ELSEWHERE
            case HTTPStatus.NOT_FOUND:
                # A start answered with 404 reached a task manager without the route; a read, one that lost the cleanup.
                return None if posted else CleanupWait.UNKNOWN
            case _:
                raise
    try:
        return CleanupJob.model_validate_json(response.content)
    except ValidationError as exc:
        raise TaskHistoryCleanupError(
            message=(
                f"The task manager answered {response.status_code} with no cleanup that Infrahub can read "
                f"({_errors(error=exc)})"
            )
        ) from exc


def _refusal(response: httpx.Response) -> str:
    """Return the reason the task manager gave for refusing the cleanup, or its status when the answer holds none."""
    try:
        return _ErrorAnswer.model_validate_json(response.content).detail
    except ValidationError:
        return f"The task manager refused the cleanup with {response.status_code} {response.reason_phrase}"


def _errors(error: ValidationError) -> str:
    """Return the location and message of each validation error on one line, without the input, which can be a whole page."""
    return "; ".join(
        f"{'.'.join(str(part) for part in detail['loc'])}: {detail['msg']}" if detail["loc"] else detail["msg"]
        for detail in error.errors(include_url=False)
    )


def _duration(duration: timedelta) -> str:
    seconds = int(duration.total_seconds())
    if seconds < 60:
        return f"{seconds} seconds"
    return f"{seconds // 60} minutes"
