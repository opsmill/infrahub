from __future__ import annotations

import os
import re
import signal
import subprocess  # noqa: S404 - only a process of its own can receive Ctrl+C at the prompt
import sys
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from infrahub.cli import app
from infrahub.cli.tasks import flush_old_flow_runs
from tests.helpers.task_history_api import (
    CLEANUP_PATH,
    RecordedConsole,
    RecordedRequest,
    ScriptedTaskManager,
    polled,
    refused,
    route_missing,
    running_elsewhere,
    started,
    unknown_cleanup,
    unreachable,
)

ANSI_STYLE = re.compile(r"\x1b\[[0-9;]*m")
BACKEND_DIRECTORY = Path(__file__).parents[3]
EXIT_TIMEOUT_SECONDS = 20
# The prompt ends its first line, so that the test can wait for it by reading one line.
COMMAND_AT_THE_PROMPT = """
import httpx

from infrahub.cli import app, tasks
from tests.helpers.task_history_api import ScriptedTaskManager

task_manager = ScriptedTaskManager(responses=[httpx.Response(428, json={"detail": "Keep only 7 days?\\n"})])
tasks.get_client = lambda sync_client: task_manager.client()
app(["tasks", "flush", "flow-runs", "--days-to-keep", "7"])
"""


async def _flush(task_manager: ScriptedTaskManager, console: RecordedConsole, rewrite: bool = False) -> int:
    async with task_manager.client() as client:
        return await flush_old_flow_runs(
            client=client, rewrite=rewrite, console=console.console, poll_interval=timedelta(0)
        )


@dataclass
class RewriteOptionCase:
    name: str
    rewrite: bool
    expected_body: dict[str, str]


REWRITE_OPTION_CASES: list[RewriteOptionCase] = [
    RewriteOptionCase(name="with_rewrite", rewrite=True, expected_body={"rewrite": "if_freed"}),
    RewriteOptionCase(name="without_rewrite", rewrite=False, expected_body={"rewrite": "never"}),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REWRITE_OPTION_CASES])
async def test_the_rewrite_option_asks_the_task_manager_to_rewrite_the_freed_tables(case: RewriteOptionCase) -> None:
    """The rewrite option asks for a rewrite of each table that is mostly free space, and none is asked for without it."""
    mode = case.expected_body["rewrite"]
    task_manager = ScriptedTaskManager(responses=[started(rewrite=mode), polled(rewrite=mode, state="completed")])

    exit_code = await _flush(task_manager=task_manager, console=RecordedConsole(), rewrite=case.rewrite)

    assert exit_code == 0
    assert task_manager.requests[0] == RecordedRequest(method="POST", path=CLEANUP_PATH, body=case.expected_body)


async def test_the_rewrite_option_follows_a_cleanup_already_running_to_its_own_summary() -> None:
    """With the rewrite option, a cleanup already running is reported from the progress it had when joined to its end."""
    task_manager = ScriptedTaskManager(
        responses=[
            started(rewrite="if_freed", current_day="2026-01-15", deleted_runs=7),
            polled(
                rewrite="if_freed",
                state="completed",
                rewritten=["flow_run", "log"],
                current_day="2026-01-15",
                deleted_runs=7,
                size_before=3_000_000,
                size_after=1_000_000,
            ),
        ]
    )
    console = RecordedConsole()

    exit_code = await _flush(task_manager=task_manager, console=console, rewrite=True)

    assert exit_code == 0
    assert task_manager.requests == [
        RecordedRequest(method="POST", path=CLEANUP_PATH, body={"rewrite": "if_freed"}),
        RecordedRequest(method="GET", path=f"{CLEANUP_PATH}/job-1"),
    ]
    assert console.lines == [
        "Deleting the runs that ended on 2026-01-15, 7 runs deleted so far",
        "Deleted 7 runs that ended before 2026-09-04 00:00 UTC",
        "Task history and activity log tables: 3.0 MB before, 1.0 MB after",
        "Rewrote flow_run, log",
    ]


async def test_progress_lines_then_the_summary_with_each_table_are_printed() -> None:
    """Each change of progress prints a line, then the summary gives the sizes and what the rewrite did with each table."""
    task_manager = ScriptedTaskManager(
        responses=[
            started(rewrite="if_freed"),
            polled(rewrite="if_freed", current_day="2026-01-15", deleted_runs=1),
            polled(rewrite="if_freed", current_day="2026-01-16", deleted_runs=1200),
            polled(
                rewrite="if_freed",
                state="completed",
                rewritten=["flow_run", "flow_run_state", "task_run"],
                mostly_live=["events", "event_resources"],
                not_rewritten=["log"],
                timed_out=["task_run_state"],
                failed=["artifact"],
                current_day="2026-01-16",
                deleted_runs=1234,
                size_before=25_300_000_000,
                size_after=1_200_000_000,
            ),
        ]
    )
    console = RecordedConsole()

    exit_code = await _flush(task_manager=task_manager, console=console, rewrite=True)

    assert exit_code == 0
    assert console.lines == [
        "Deleting the runs that ended on 2026-01-15, 1 run deleted so far",
        "Deleting the runs that ended on 2026-01-16, 1200 runs deleted so far",
        "Deleted 1234 runs that ended before 2026-09-04 00:00 UTC",
        "Task history and activity log tables: 25.3 GB before, 1.2 GB after",
        "Rewrote flow_run, flow_run_state, task_run",
        "Left events, event_resources as they are, because their live rows hold at least half of their disk space",
        "Did not rewrite log, which stayed locked by other sessions",
        "Did not rewrite task_run_state, whose rewrite took longer than its time limit and was stopped",
        "Did not rewrite artifact, whose rewrite failed with a database error; the task manager log has the details",
    ]


async def test_a_rewrite_that_found_no_freed_table_says_so() -> None:
    """A cleanup asked to rewrite that reports no table, as on SQLite, says that no table was rewritten."""
    task_manager = ScriptedTaskManager(
        responses=[started(rewrite="if_freed"), polled(rewrite="if_freed", state="completed")]
    )
    console = RecordedConsole()

    exit_code = await _flush(task_manager=task_manager, console=console, rewrite=True)

    assert exit_code == 0
    assert console.lines == ["Deleted 0 runs that ended before 2026-09-04 00:00 UTC", "No table rewritten"]


async def test_a_cleanup_that_rewrote_nothing_on_a_database_without_sizes_says_so() -> None:
    """Without sizes from the task manager the summary leaves them out, and says no table was rewritten."""
    task_manager = ScriptedTaskManager(responses=[running_elsewhere(), started(), polled(state="completed")])
    console = RecordedConsole()

    exit_code = await _flush(task_manager=task_manager, console=console)

    assert exit_code == 0
    assert console.lines == [
        "Waiting to start the cleanup, because another cleanup holds the lock",
        "Deleted 0 runs that ended before 2026-09-04 00:00 UTC",
        "Tables not rewritten",
    ]


@pytest.mark.usefixtures("prefect_client_without_retries")
async def test_each_wait_prints_one_line_when_it_starts_or_its_reason_changes() -> None:
    """A wait prints its reason once, however many times the start is posted again, and again when the reason changes."""
    task_manager = ScriptedTaskManager(
        responses=[
            running_elsewhere(),
            running_elsewhere(),
            started(),
            unknown_cleanup(),
            started(id="job-2"),
            unreachable(),
            unreachable(),
            started(id="job-3"),
            polled(id="job-3", state="completed"),
        ]
    )
    console = RecordedConsole()

    exit_code = await _flush(task_manager=task_manager, console=console)

    assert exit_code == 0
    assert console.lines == [
        "Waiting to start the cleanup, because another cleanup holds the lock",
        "Waiting to start the cleanup, because the task manager that answered does not hold the cleanup, "
        "which another task manager may run or a restart ended",
        "Waiting to start the cleanup, because the task manager could not be reached",
        "Deleted at least 0 runs that ended before 2026-09-04 00:00 UTC",
        "Tables not rewritten",
    ]


@pytest.mark.usefixtures("prefect_client_without_retries")
async def test_the_runs_of_a_cleanup_lost_in_a_restart_are_counted_in_the_progress_and_the_summary() -> None:
    """After a restart the runs the lost cleanup had deleted when last seen are added to those of the next cleanup."""
    task_manager = ScriptedTaskManager(
        responses=[
            started(),
            polled(current_day="2026-01-15", deleted_runs=900_000),
            unreachable(),
            started(id="job-2"),
            polled(id="job-2", current_day="2026-02-01", deleted_runs=5_000),
            polled(id="job-2", state="completed", current_day="2026-02-01", deleted_runs=5_000),
        ]
    )
    console = RecordedConsole()

    exit_code = await _flush(task_manager=task_manager, console=console)

    assert exit_code == 0
    assert console.lines == [
        "Deleting the runs that ended on 2026-01-15, 900000 runs deleted so far",
        "Waiting to start the cleanup, because the task manager could not be reached",
        "Deleting the runs that ended on 2026-02-01, 905000 runs deleted so far",
        "Deleted at least 905000 runs that ended before 2026-09-04 00:00 UTC",
        "Tables not rewritten",
    ]


async def test_a_task_manager_without_the_cleanup_fails_the_command() -> None:
    """A task manager that does not provide the cleanup is reported as an error, because nothing was deleted."""
    task_manager = ScriptedTaskManager(responses=[route_missing()])
    console = RecordedConsole()

    exit_code = await _flush(task_manager=task_manager, console=console, rewrite=True)

    assert exit_code == 1
    assert console.lines == [
        "ERROR The task manager does not provide the task history cleanup, so nothing was deleted; "
        "run the command again once the task manager runs the same Infrahub release as this command"
    ]


async def test_a_failed_cleanup_prints_its_error_and_fails() -> None:
    """A cleanup that fails in the task manager prints the error it recorded and exits with code 1."""
    task_manager = ScriptedTaskManager(
        responses=[
            started(),
            polled(current_day="2026-01-15", deleted_runs=7),
            polled(
                state="failed",
                current_day="2026-01-15",
                deleted_runs=7,
                error="The cleanup failed with DBAPIError; the task manager log has the details",
            ),
        ]
    )
    console = RecordedConsole()

    exit_code = await _flush(task_manager=task_manager, console=console)

    assert exit_code == 1
    assert console.lines == [
        "Deleting the runs that ended on 2026-01-15, 7 runs deleted so far",
        "ERROR The cleanup failed with DBAPIError; the task manager log has the details",
        "Deleted 7 runs before the failure",
    ]


async def test_a_cleanup_that_failed_after_a_lost_one_prints_the_runs_both_deleted() -> None:
    """A cleanup that fails after the task manager lost the one before it prints the runs both had deleted."""
    task_manager = ScriptedTaskManager(
        responses=[
            started(),
            polled(current_day="2026-01-15", deleted_runs=900),
            unknown_cleanup(),
            started(id="job-2"),
            polled(
                id="job-2",
                state="failed",
                current_day="2026-02-01",
                deleted_runs=3,
                error="The cleanup failed with DBAPIError; the task manager log has the details",
            ),
        ]
    )
    console = RecordedConsole()

    exit_code = await _flush(task_manager=task_manager, console=console)

    assert exit_code == 1
    assert console.lines == [
        "Deleting the runs that ended on 2026-01-15, 900 runs deleted so far",
        "Waiting to start the cleanup, because the task manager that answered does not hold the cleanup, "
        "which another task manager may run or a restart ended",
        "ERROR The cleanup failed with DBAPIError; the task manager log has the details",
        "Deleted at least 903 runs before the failure",
    ]


@dataclass
class FailedAfterRewriteCase:
    name: str
    deleted_runs: int
    rewritten: list[str]
    mostly_live: list[str]
    not_rewritten: list[str]
    expected_committed: list[str]


FAILED_AFTER_REWRITE_CASES: list[FailedAfterRewriteCase] = [
    FailedAfterRewriteCase(
        name="every_table_rewritten",
        deleted_runs=1,
        rewritten=["flow_run", "events"],
        mostly_live=[],
        not_rewritten=[],
        expected_committed=["Deleted 1 run before the failure", "Rewrote flow_run, events"],
    ),
    FailedAfterRewriteCase(
        name="tables_left_mostly_live_or_locked",
        deleted_runs=40,
        rewritten=["flow_run"],
        mostly_live=["events"],
        not_rewritten=["log", "artifact"],
        expected_committed=[
            "Deleted 40 runs before the failure",
            "Rewrote flow_run",
            "Left events as they are, because their live rows hold at least half of their disk space",
            "Did not rewrite log, artifact, which stayed locked by other sessions",
        ],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILED_AFTER_REWRITE_CASES])
async def test_a_cleanup_that_failed_after_its_rewrite_prints_what_it_deleted_and_rewrote(
    case: FailedAfterRewriteCase,
) -> None:
    """A cleanup that failed once its rewrite had run prints the runs it deleted and the tables it rewrote."""
    task_manager = ScriptedTaskManager(
        responses=[
            started(rewrite="if_freed"),
            polled(
                rewrite="if_freed",
                state="failed",
                rewritten=case.rewritten,
                mostly_live=case.mostly_live,
                deleted_runs=case.deleted_runs,
                not_rewritten=case.not_rewritten,
                size_before=1000,
                error="The cleanup failed with DBAPIError; the task manager log has the details",
            ),
        ]
    )
    console = RecordedConsole()

    exit_code = await _flush(task_manager=task_manager, console=console, rewrite=True)

    assert exit_code == 1
    assert console.lines == [
        "ERROR The cleanup failed with DBAPIError; the task manager log has the details",
        *case.expected_committed,
    ]


async def test_an_unreachable_task_manager_prints_the_error_and_fails() -> None:
    """A task manager that cannot be reached prints the transport error on one line and exits with code 1."""
    task_manager = ScriptedTaskManager(responses=[unreachable()])
    console = RecordedConsole()

    exit_code = await _flush(task_manager=task_manager, console=console, rewrite=True)

    assert exit_code == 1
    assert task_manager.requests == [RecordedRequest(method="POST", path=CLEANUP_PATH, body={"rewrite": "if_freed"})]
    assert console.lines == ["ERROR ConnectError: All connection attempts failed"]


async def test_a_refused_cleanup_prints_why_and_fails() -> None:
    """A cleanup the task manager refuses prints its reason on one line and exits with code 1, without waiting."""
    task_manager = ScriptedTaskManager(responses=[refused()])
    console = RecordedConsole()

    exit_code = await _flush(task_manager=task_manager, console=console, rewrite=True)

    assert exit_code == 1
    assert task_manager.requests == [RecordedRequest(method="POST", path=CLEANUP_PATH, body={"rewrite": "if_freed"})]
    assert console.lines == [
        "ERROR Old task runs are not deleted, because PREFECT_SERVER_SERVICES_DB_VACUUM_ENABLED does not turn on flow_runs"
    ]


async def test_an_unexpected_answer_prints_the_error_and_fails() -> None:
    """An error answer other than the ones the cleanup expects prints the error and exits with code 1."""
    task_manager = ScriptedTaskManager(responses=[httpx.Response(status_code=500, json={"detail": "boom"})])
    console = RecordedConsole()

    exit_code = await _flush(task_manager=task_manager, console=console)

    assert exit_code == 1
    assert console.lines == [
        "ERROR PrefectHTTPStatusError: Server error '500 Internal Server Error' for url "
        "'http://task-manager:4200/api/infrahub/task-history/cleanup' - Response: {'detail': 'boom'} - "
        "For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500"
    ]


async def test_an_answer_without_a_cleanup_prints_the_error_on_one_line_and_fails() -> None:
    """An answer that holds no cleanup, such as one with a state this release does not know, prints one error line."""
    task_manager = ScriptedTaskManager(responses=[started(), polled(state="cancelled")])
    console = RecordedConsole()

    exit_code = await _flush(task_manager=task_manager, console=console)

    assert exit_code == 1
    assert console.lines == [
        "ERROR The task manager answered 200 with no cleanup that Infrahub can read "
        "(state: Input should be 'running', 'completed' or 'failed')"
    ]


def test_batch_size_is_no_longer_an_option() -> None:
    result = CliRunner().invoke(app, ["tasks", "flush", "flow-runs", "--batch-size", "30"], env={"COLUMNS": "200"})

    errors = [line.strip("│ ") for line in ANSI_STYLE.sub("", result.output).splitlines() if "No such option" in line]
    assert (result.exit_code, errors) == (2, ["No such option '--batch-size'."])


@pytest.mark.parametrize("days", ["0", "366", "1.5"])
def test_days_to_keep_requires_whole_days_within_retention_limits(days: str) -> None:
    result = CliRunner().invoke(app, ["tasks", "flush", "flow-runs", "--days-to-keep", days], env={"COLUMNS": "200"})

    assert result.exit_code == 2
    assert "--days-to-keep" in ANSI_STYLE.sub("", result.output)


async def test_declining_shorter_retention_stops_before_starting_a_job() -> None:
    task_manager = ScriptedTaskManager(responses=[httpx.Response(428, json={"detail": "Keep only 7 days?"})])
    console = RecordedConsole()
    async with task_manager.client() as client:
        exit_code = await flush_old_flow_runs(
            client=client, rewrite=False, console=console.console, days_to_keep=7, confirm=lambda _: False
        )

    assert exit_code == 1
    assert console.lines == ["ERROR Shorter retention was not confirmed, so this command started no cleanup"]
    assert task_manager.requests == [
        RecordedRequest(method="POST", path=CLEANUP_PATH, body={"rewrite": "never", "days_to_keep": 7})
    ]


def test_one_interrupt_at_the_confirmation_prompt_ends_the_command() -> None:
    """One Ctrl+C at the prompt ends the command with code 1, without an answer and without starting a cleanup."""
    with subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", COMMAND_AT_THE_PROMPT],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=os.environ | {"PYTHONPATH": str(BACKEND_DIRECTORY)},
    ) as command:
        assert command.stdout
        assert command.stderr
        prompt = command.stdout.readline()
        command.send_signal(signal.SIGINT)
        try:
            # Standard input stays open while waiting, because closing it would also end the prompt.
            exit_code = command.wait(timeout=EXIT_TIMEOUT_SECONDS)
        finally:
            command.kill()
        last_error = ANSI_STYLE.sub("", command.stderr.read()).splitlines()[-1]

    assert (prompt, exit_code, last_error) == ("Keep only 7 days?\n", 1, "Aborted.")


@pytest.mark.usefixtures("prefect_client_without_retries")
@pytest.mark.parametrize("interruption", [running_elsewhere(), unreachable()], ids=["busy", "lost_response"])
async def test_confirmation_and_rewrite_stay_with_the_override_on_retry(
    interruption: httpx.Response | httpx.TransportError,
) -> None:
    prompt = "The task manager keeps 30 days. Keep only 7 days?"
    task_manager = ScriptedTaskManager(
        responses=[httpx.Response(428, json={"detail": prompt}), interruption, started(state="completed")]
    )
    prompts: list[str] = []

    def confirm(message: str) -> bool:
        prompts.append(message)
        return True

    async with task_manager.client() as client:
        exit_code = await flush_old_flow_runs(
            client=client,
            rewrite=True,
            console=RecordedConsole().console,
            days_to_keep=7,
            confirm=confirm,
            poll_interval=timedelta(0),
        )

    assert exit_code == 0
    assert prompts == [prompt]
    request = {"rewrite": "if_freed", "days_to_keep": 7}
    confirmed = RecordedRequest(method="POST", path=CLEANUP_PATH, body=request | {"confirm_shorter_retention": True})
    assert task_manager.requests == [
        RecordedRequest(method="POST", path=CLEANUP_PATH, body=request),
        confirmed,
        confirmed,
    ]


@pytest.mark.parametrize("response", [httpx.Response(428, text="Unknown precondition"), httpx.Response(422)])
async def test_an_unrecognized_override_never_falls_back_to_configured_retention(response: httpx.Response) -> None:
    task_manager = ScriptedTaskManager(responses=[response])

    async with task_manager.client() as client:
        exit_code = await flush_old_flow_runs(
            client=client, rewrite=False, console=RecordedConsole().console, days_to_keep=90
        )

    assert exit_code == 1
    assert task_manager.requests == [
        RecordedRequest(method="POST", path=CLEANUP_PATH, body={"rewrite": "never", "days_to_keep": 90})
    ]
