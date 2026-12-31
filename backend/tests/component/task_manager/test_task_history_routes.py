from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import httpx
import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from prefect.server.database import aprovide_database_interface
from prefect.server.schemas.states import StateType
from prefect.settings import temporary_settings
from tests.adapters.task_history import (
    FailingRewriter,
    LockedDayTables,
    LosableCleanupLock,
    RecordingRewriter,
    UnansweredRewriter,
)
from tests.helpers.task_manager_seed import days_ago, seed_flow_run, task_manager_database

from infrahub.prefect_server.app import router
from infrahub.prefect_server.task_history import (
    CleanupJobs,
    ProcessCleanupLock,
    TableSpace,
    TaskHistoryCleanup,
    TaskHistoryTables,
    build_task_history_cleanup,
    get_cleanup_jobs,
    get_cleanup_lock,
)
from infrahub.prefect_server.task_history_models import CleanupRewrite

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Generator
    from pathlib import Path
    from uuid import UUID

    from prefect.server.database import PrefectDBInterface

    from infrahub.prefect_server.task_history import TableRewriter

CLEANUP_URL = "/infrahub/task-history/cleanup"
SIZE_URL = "/infrahub/task-history/size"
OLD_RUN_END = datetime(2026, 1, 15, 12, tzinfo=UTC)
OLD_RUNS = 3
RECENT_RUNS = 2
# A freed table, a freed table that stays locked, and a mostly live table.
SPACES = {
    "flow_run": TableSpace(disk_bytes=1000, live_bytes=100),
    "log": TableSpace(disk_bytes=1000, live_bytes=100),
    "events": TableSpace(disk_bytes=1000, live_bytes=900),
}
LOCKED = ("log",)
REWRITE_CALLS = ["space flow_run", "space log", "space events", "rewrite flow_run log", "total_size"]
REWRITE_OUTCOME = {
    "rewritten": ["flow_run"],
    "mostly_live": ["events"],
    "not_rewritten": ["log"],
    "timed_out": [],
    "failed": [],
}
LOST_LOCK_ERROR = "The cleanup stopped, because it could not confirm that it holds the cleanup lock; start it again"
RUNS_LOCKED_ERROR = "The runs that ended on 2026-01-15 stayed locked by another session for more than 60 seconds, so the cleanup stopped"


@pytest.fixture
def db(task_manager_database_path: Path) -> PrefectDBInterface:
    return task_manager_database(task_manager_database_path)


@pytest.fixture
def cleanup_lock() -> ProcessCleanupLock:
    return ProcessCleanupLock()


@pytest.fixture
async def cleanup_lock_held_elsewhere(cleanup_lock: ProcessCleanupLock) -> AsyncIterator[None]:
    """The cleanup lock held, as another task manager would hold it, until the test ends."""
    assert await cleanup_lock.try_acquire()
    yield
    await cleanup_lock.release()


@pytest.fixture
def app(db: PrefectDBInterface, cleanup_lock: ProcessCleanupLock) -> Generator[FastAPI]:
    """Infrahub's task manager routes on the test's own database, cleanup registry and cleanup lock."""
    app = FastAPI()
    app.include_router(router)
    jobs = CleanupJobs(cancelled_step_time_limit=timedelta(seconds=30))
    app.dependency_overrides[aprovide_database_interface] = lambda: db
    app.dependency_overrides[get_cleanup_jobs] = lambda: jobs
    app.dependency_overrides[get_cleanup_lock] = lambda: cleanup_lock
    # The test session's environment turns off every one of Prefect's cleanups, which would refuse each start.
    with temporary_settings(
        updates={
            "server.services.db_vacuum.retention_period": timedelta(days=30),
            "server.services.db_vacuum.enabled": {"events", "flow_runs"},
        }
    ):
        yield app


def _client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _rewrite_through(app: FastAPI, db: PrefectDBInterface, rewriter: TableRewriter) -> None:
    """Have the routes run their cleanups with the rewriter, which SQLite has none of."""
    app.dependency_overrides[build_task_history_cleanup] = lambda: TaskHistoryCleanup(
        tables=TaskHistoryTables(db=db, ids_per_statement=999, lock_timeout=None),
        rewriter=rewriter,
        runs_per_transaction=1000,
    )


async def _seed_old_run(db: PrefectDBInterface) -> UUID:
    run = await seed_flow_run(
        db=db, state_type=StateType.COMPLETED, start_time=OLD_RUN_END - timedelta(hours=1), end_time=OLD_RUN_END
    )
    return run.id


async def _seed_old_and_recent_runs(db: PrefectDBInterface) -> set[UUID]:
    """Seed old runs, which the cleanup deletes, and recent ones.

    Returns:
        The recent runs, which the cleanup keeps.

    """
    for _ in range(OLD_RUNS):
        await _seed_old_run(db=db)
    recent = [
        await seed_flow_run(db=db, state_type=StateType.COMPLETED, start_time=days_ago(6), end_time=days_ago(5))
        for _ in range(RECENT_RUNS)
    ]
    return {run.id for run in recent}


async def _flow_run_ids(db: PrefectDBInterface) -> set[UUID]:
    async with db.session_context() as session:
        return set(await session.scalars(sa.select(db.FlowRun.id)))


async def _finished_job(client: httpx.AsyncClient, job_id: str) -> dict[str, Any]:
    async with asyncio.timeout(30):
        while True:
            job: dict[str, Any] = (await client.get(f"{CLEANUP_URL}/{job_id}")).json()
            if job["state"] != "running":
                return job
            await asyncio.sleep(0.05)


@dataclass
class SecondStartCase:
    name: str
    first: CleanupRewrite
    second: CleanupRewrite


SECOND_START_CASES: list[SecondStartCase] = [
    SecondStartCase(name="never_raised_to_if_freed", first=CleanupRewrite.NEVER, second=CleanupRewrite.IF_FREED),
    SecondStartCase(name="if_freed_kept_against_never", first=CleanupRewrite.IF_FREED, second=CleanupRewrite.NEVER),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in SECOND_START_CASES])
async def test_a_second_start_returns_the_running_cleanup_with_the_stronger_rewrite(
    app: FastAPI, db: PrefectDBInterface, case: SecondStartCase
) -> None:
    """A start while a cleanup runs returns that cleanup, which then rewrites the freed tables if either start asks for it."""
    recent_runs = await _seed_old_and_recent_runs(db=db)
    rewriter = RecordingRewriter(spaces=SPACES, locked=LOCKED, pause_at_call=1)
    _rewrite_through(app=app, db=db, rewriter=rewriter)

    async with _client(app) as client:
        first = await client.post(CLEANUP_URL, json={"rewrite": case.first.value})
        await rewriter.wait_until_paused()
        second = await client.post(CLEANUP_URL, json={"rewrite": case.second.value})
        rewriter.resume()
        job = first.json()
        finished = await _finished_job(client=client, job_id=job["id"])

    assert (first.status_code, second.status_code) == (202, 202)
    assert (job["rewrite"], second.json()) == (case.first.value, job | {"rewrite": "if_freed"})
    assert finished == job | REWRITE_OUTCOME | {
        "state": "completed",
        "rewrite": "if_freed",
        "deleted_runs": OLD_RUNS,
        "current_day": "2026-01-15",
        "size_before": 1000,
        "size_after": 100,
    }
    assert rewriter.calls == ["total_size", *REWRITE_CALLS]
    assert await _flow_run_ids(db=db) == recent_runs


async def test_a_rewrite_asked_after_the_cleanup_decided_against_one_makes_it_decide_again(
    app: FastAPI, db: PrefectDBInterface
) -> None:
    """A rewrite asked for after the cleanup decided against one is decided again, and rewrites the freed tables once."""
    await _seed_old_and_recent_runs(db=db)
    # The size measured after the decision against a rewrite, where the second start arrives.
    rewriter = RecordingRewriter(spaces=SPACES, locked=LOCKED, pause_at_call=2)
    _rewrite_through(app=app, db=db, rewriter=rewriter)

    async with _client(app) as client:
        started = await client.post(CLEANUP_URL, json={"rewrite": "never"})
        await rewriter.wait_until_paused()
        raised = await client.post(CLEANUP_URL, json={"rewrite": "if_freed"})
        rewriter.resume()
        finished = await _finished_job(client=client, job_id=started.json()["id"])

    assert raised.json()["id"] == started.json()["id"]
    assert rewriter.calls == ["total_size", "total_size", *REWRITE_CALLS]
    assert (finished["state"], finished["rewrite"], finished["size_after"]) == ("completed", "if_freed", 100)
    assert {key: finished[key] for key in REWRITE_OUTCOME} == REWRITE_OUTCOME


async def test_a_rewrite_asked_after_the_cleanup_rewrote_rewrites_nothing_more(
    app: FastAPI, db: PrefectDBInterface
) -> None:
    """A rewrite asked for after the cleanup rewrote the freed tables leaves them as they are."""
    await _seed_old_and_recent_runs(db=db)
    # The size measured after the rewrite, where the second start arrives.
    rewriter = RecordingRewriter(spaces=SPACES, locked=LOCKED, pause_at_call=6)
    _rewrite_through(app=app, db=db, rewriter=rewriter)

    async with _client(app) as client:
        started = await client.post(CLEANUP_URL, json={"rewrite": "if_freed"})
        await rewriter.wait_until_paused()
        again = await client.post(CLEANUP_URL, json={"rewrite": "if_freed"})
        rewriter.resume()
        finished = await _finished_job(client=client, job_id=started.json()["id"])

    assert again.json()["id"] == started.json()["id"]
    assert rewriter.calls == ["total_size", *REWRITE_CALLS]
    assert (finished["state"], finished["rewrite"], finished["size_after"]) == ("completed", "if_freed", 100)
    assert {key: finished[key] for key in REWRITE_OUTCOME} == REWRITE_OUTCOME


async def test_a_start_after_a_completed_cleanup_starts_a_new_cleanup(app: FastAPI, db: PrefectDBInterface) -> None:
    """A completed cleanup frees this task manager and the cleanup lock for the next start."""
    await _seed_old_run(db=db)

    async with _client(app) as client:
        first = (await client.post(CLEANUP_URL, json={"rewrite": "never"})).json()
        completed = await _finished_job(client=client, job_id=first["id"])
        second = await client.post(CLEANUP_URL, json={"rewrite": "never"})
        assert second.status_code == 202, second.json()
        completed_again = await _finished_job(client=client, job_id=second.json()["id"])

    assert completed == first | {"state": "completed", "deleted_runs": 1, "current_day": "2026-01-15"}
    assert second.json()["id"] != first["id"]
    assert completed_again == second.json() | {"state": "completed", "deleted_runs": 0, "current_day": None}


async def test_a_start_after_a_failed_cleanup_starts_a_new_cleanup(app: FastAPI, db: PrefectDBInterface) -> None:
    """A failed cleanup frees this task manager and the cleanup lock for the next start."""
    await _seed_old_run(db=db)
    _rewrite_through(app=app, db=db, rewriter=FailingRewriter())
    failure = {
        "state": "failed",
        "size_before": 1000,
        "error": "The cleanup failed with RuntimeError; the task manager log has the details",
    }

    async with _client(app) as client:
        first = (await client.post(CLEANUP_URL, json={"rewrite": "if_freed"})).json()
        failed = await _finished_job(client=client, job_id=first["id"])
        second = await client.post(CLEANUP_URL, json={"rewrite": "if_freed"})
        assert second.status_code == 202, second.json()
        failed_again = await _finished_job(client=client, job_id=second.json()["id"])

    assert failed == first | failure | {"deleted_runs": 1, "current_day": "2026-01-15"}
    assert second.json()["id"] != first["id"]
    assert failed_again == second.json() | failure | {"deleted_runs": 0, "current_day": None}


async def test_cleanup_history_evicts_the_oldest_job_only_when_a_new_one_starts(
    app: FastAPI, db: PrefectDBInterface
) -> None:
    jobs = CleanupJobs(cancelled_step_time_limit=timedelta(seconds=30), max_jobs=2)
    app.dependency_overrides[get_cleanup_jobs] = lambda: jobs
    _rewrite_through(app=app, db=db, rewriter=FailingRewriter())
    async with _client(app) as client:
        first = (await client.post(CLEANUP_URL, json={"rewrite": "if_freed"})).json()
        failed = await _finished_job(client=client, job_id=first["id"])
        second = (await client.post(CLEANUP_URL, json={"rewrite": "never"})).json()
        completed = await _finished_job(client=client, job_id=second["id"])
        assert (failed["state"], completed["state"]) == ("failed", "completed")
        assert (await client.get(f"{CLEANUP_URL}/{first['id']}")).json() == failed

        rewriter = RecordingRewriter(spaces=SPACES, pause_at_call=1)
        _rewrite_through(app=app, db=db, rewriter=rewriter)
        third = (await client.post(CLEANUP_URL, json={"rewrite": "never"})).json()
        await rewriter.wait_until_paused()
        try:
            assert (await client.post(CLEANUP_URL, json={"rewrite": "never"})).json() == third
            assert (await client.get(f"{CLEANUP_URL}/{first['id']}")).status_code == 404
            assert (await client.get(f"{CLEANUP_URL}/{second['id']}")).json() == completed
            assert (await client.get(f"{CLEANUP_URL}/{third['id']}")).json() == third
        finally:
            rewriter.resume()
            await _finished_job(client=client, job_id=third["id"])

        fourth = (await client.post(CLEANUP_URL, json={"rewrite": "never"})).json()
        await _finished_job(client=client, job_id=fourth["id"])
        assert (await client.get(f"{CLEANUP_URL}/{second['id']}")).status_code == 404


async def test_a_cleanup_that_loses_its_lock_fails_keeps_its_deletes_and_lets_the_next_start_run(
    app: FastAPI, db: PrefectDBInterface
) -> None:
    """A cleanup that can no longer confirm it holds the lock stops its rewrite and fails, keeping the runs it deleted.

    The next start takes the lock and runs to its end.
    """
    recent_runs = await _seed_old_and_recent_runs(db=db)
    lock = LosableCleanupLock()
    app.dependency_overrides[get_cleanup_lock] = lambda: lock
    # The rewrite of the freed tables, where the lock is lost before the rewrite reports a table.
    rewriter = RecordingRewriter(spaces=SPACES, locked=LOCKED, pause_at_call=5)
    _rewrite_through(app=app, db=db, rewriter=rewriter)

    async with _client(app) as client:
        first = (await client.post(CLEANUP_URL, json={"rewrite": "if_freed"})).json()
        await rewriter.wait_until_paused()
        lock.lose()
        failed = await _finished_job(client=client, job_id=first["id"])
        second = await client.post(CLEANUP_URL, json={"rewrite": "never"})
        assert second.status_code == 202, second.json()
        completed = await _finished_job(client=client, job_id=second.json()["id"])

    assert failed == first | {
        "state": "failed",
        "deleted_runs": OLD_RUNS,
        "current_day": "2026-01-15",
        "size_before": 1000,
        "mostly_live": ["events"],
        "error": LOST_LOCK_ERROR,
    }
    assert completed == second.json() | {"state": "completed", "deleted_runs": 0, "size_before": 100, "size_after": 100}
    assert rewriter.calls == [
        "total_size",
        "space flow_run",
        "space log",
        "space events",
        "rewrite flow_run log",
        "total_size",
        "total_size",
    ]
    assert await _flow_run_ids(db=db) == recent_runs


async def test_a_cleanup_that_loses_its_lock_fails_without_waiting_for_a_step_that_does_not_stop(
    app: FastAPI, db: PrefectDBInterface
) -> None:
    """A cleanup that loses its lock fails while its cancelled rewrite still waits for the database to answer.

    The next start takes the lock and runs to its end.
    """
    await _seed_old_run(db=db)
    lock = LosableCleanupLock()
    jobs = CleanupJobs(cancelled_step_time_limit=timedelta(milliseconds=50))
    app.dependency_overrides[get_cleanup_lock] = lambda: lock
    app.dependency_overrides[get_cleanup_jobs] = lambda: jobs
    rewriter = UnansweredRewriter()
    _rewrite_through(app=app, db=db, rewriter=rewriter)

    async with _client(app) as client:
        first = (await client.post(CLEANUP_URL, json={"rewrite": "if_freed"})).json()
        await rewriter.wait_until_rewriting()
        lock.lose()
        failed = await _finished_job(client=client, job_id=first["id"])
        rewrite_ended_before_the_job = rewriter.ended
        second = await client.post(CLEANUP_URL, json={"rewrite": "never"})
        assert second.status_code == 202, second.json()
        completed = await _finished_job(client=client, job_id=second.json()["id"])
    rewriter.answer()
    await rewriter.wait_until_ended()

    assert rewrite_ended_before_the_job is False
    assert failed == first | {
        "state": "failed",
        "deleted_runs": 1,
        "current_day": "2026-01-15",
        "size_before": 1000,
        "error": LOST_LOCK_ERROR,
    }
    assert second.json()["id"] != first["id"]
    assert completed == second.json() | {"state": "completed", "size_before": 1000, "size_after": 1000}


async def test_a_cleanup_stopped_by_runs_locked_elsewhere_fails_naming_their_day_and_frees_the_lock(
    app: FastAPI, db: PrefectDBInterface
) -> None:
    """A cleanup whose delete waits past the lock timeout fails with an error that names the day, deleting nothing of it.

    The next start takes the cleanup lock.
    """
    old_run = await _seed_old_run(db=db)
    app.dependency_overrides[build_task_history_cleanup] = lambda: TaskHistoryCleanup(
        tables=LockedDayTables(db=db, ids_per_statement=999, lock_timeout=None),
        rewriter=None,
        runs_per_transaction=1000,
    )

    async with _client(app) as client:
        first = (await client.post(CLEANUP_URL, json={"rewrite": "never"})).json()
        failed = await _finished_job(client=client, job_id=first["id"])
        second = await client.post(CLEANUP_URL, json={"rewrite": "never"})
        assert second.status_code == 202, second.json()
        await _finished_job(client=client, job_id=second.json()["id"])

    assert failed == first | {
        "state": "failed",
        "deleted_runs": 0,
        "current_day": "2026-01-15",
        "error": RUNS_LOCKED_ERROR,
    }
    assert await _flow_run_ids(db=db) == {old_run}


@pytest.mark.usefixtures("cleanup_lock_held_elsewhere")
async def test_start_is_refused_while_another_task_manager_holds_the_cleanup_lock(
    app: FastAPI, db: PrefectDBInterface
) -> None:
    """A cleanup is refused with 409, and deletes nothing, while the cleanup lock is held outside this task manager."""
    old_run = await _seed_old_run(db=db)

    async with _client(app) as client:
        response = await client.post(CLEANUP_URL, json={"rewrite": "never"})

    assert (response.status_code, response.json()) == (409, {"detail": "another cleanup holds the lock"})
    assert await _flow_run_ids(db=db) == {old_run}


async def test_a_cleanup_is_refused_and_deletes_nothing_when_the_vacuum_switch_keeps_old_task_runs(
    app: FastAPI, db: PrefectDBInterface, cleanup_lock: ProcessCleanupLock
) -> None:
    """A start is refused with 403 and the reason, takes no lock and deletes nothing, while the size still counts."""
    await _seed_old_and_recent_runs(db=db)
    seeded = await _flow_run_ids(db=db)

    with temporary_settings(updates={"server.services.db_vacuum.enabled": {"events"}}):
        async with _client(app) as client:
            started = await client.post(CLEANUP_URL, json={"rewrite": "if_freed"})
            measured = await client.get(SIZE_URL)

    assert (started.status_code, started.json()) == (
        403,
        {
            "detail": (
                "Old task runs are not deleted, because "
                "PREFECT_SERVER_SERVICES_DB_VACUUM_ENABLED does not turn on flow_runs"
            )
        },
    )
    assert (measured.status_code, measured.json()) == (
        200,
        {
            "size": None,
            "old_runs": OLD_RUNS,
            "old_runs_limit_reached": False,
            "deletion_off_reason": "PREFECT_SERVER_SERVICES_DB_VACUUM_ENABLED does not turn on flow_runs",
        },
    )
    assert len(seeded) == OLD_RUNS + RECENT_RUNS
    assert await _flow_run_ids(db=db) == seeded
    assert await cleanup_lock.try_acquire()
    await cleanup_lock.release()


async def test_an_unknown_cleanup_is_not_found(app: FastAPI) -> None:
    """Reading a cleanup the task manager does not know answers 404."""
    async with _client(app) as client:
        response = await client.get(f"{CLEANUP_URL}/unknown")

    assert (response.status_code, response.json()) == (404, {"detail": "the cleanup is unknown to this task manager"})


async def test_cleanup_on_sqlite_reports_that_it_rewrites_nothing(app: FastAPI, db: PrefectDBInterface) -> None:
    """On SQLite a cleanup asked to rewrite deletes the old runs and reports neither a table nor sizes."""
    await _seed_old_run(db=db)
    before = datetime.now(UTC)

    async with _client(app) as client:
        started = await client.post(CLEANUP_URL, json={"rewrite": "if_freed"})
        after = datetime.now(UTC)
        job = started.json()
        finished = await _finished_job(client=client, job_id=job["id"])

    assert started.status_code == 202
    assert before - timedelta(days=30) <= datetime.fromisoformat(job["cutoff"]) <= after - timedelta(days=30)
    assert finished == {
        "id": job["id"],
        "state": "completed",
        "rewrite": "if_freed",
        "cutoff": job["cutoff"],
        "deleted_runs": 1,
        "current_day": "2026-01-15",
        "size_before": None,
        "size_after": None,
        "rewritten": [],
        "mostly_live": [],
        "not_rewritten": [],
        "timed_out": [],
        "failed": [],
        "error": None,
    }
    assert await _flow_run_ids(db=db) == set()


async def test_on_sqlite_the_task_manager_counts_the_old_runs_without_measuring_the_size(
    app: FastAPI, db: PrefectDBInterface
) -> None:
    """On SQLite the task manager counts the runs older than the retention, and does not measure the size."""
    await _seed_old_and_recent_runs(db=db)

    async with _client(app) as client:
        response = await client.get(SIZE_URL)

    assert (response.status_code, response.json()) == (
        200,
        {"size": None, "old_runs": OLD_RUNS, "old_runs_limit_reached": False, "deletion_off_reason": None},
    )


async def test_shorter_retention_requires_confirmation_and_applies_to_one_cleanup(
    app: FastAPI, db: PrefectDBInterface
) -> None:
    recent = await seed_flow_run(db=db, state_type=StateType.COMPLETED, start_time=days_ago(6), end_time=days_ago(5))
    expired = await seed_flow_run(db=db, state_type=StateType.COMPLETED, start_time=days_ago(11), end_time=days_ago(10))

    async with _client(app) as client:
        request = {"days_to_keep": 7, "rewrite": "if_freed"}
        refused = await client.post(CLEANUP_URL, json=request)
        assert refused.status_code == 428
        assert "30 days" in refused.json()["detail"]
        assert "7 days" in refused.json()["detail"]
        assert await _flow_run_ids(db=db) == {recent.id, expired.id}

        started = await client.post(CLEANUP_URL, json=request | {"confirm_shorter_retention": True})
        finished = await _finished_job(client=client, job_id=started.json()["id"])
        assert (finished["state"], finished["deleted_runs"], finished["rewrite"]) == ("completed", 1, "if_freed")
        assert await _flow_run_ids(db=db) == {recent.id}

        kept = await seed_flow_run(
            db=db, state_type=StateType.COMPLETED, start_time=days_ago(11), end_time=days_ago(10)
        )
        normal = await client.post(CLEANUP_URL, json={})
        finished = await _finished_job(client=client, job_id=normal.json()["id"])
        assert (finished["state"], finished["deleted_runs"]) == ("completed", 0)
        assert await _flow_run_ids(db=db) == {recent.id, kept.id}


async def test_longer_retention_keeps_runs_for_this_cleanup_only(app: FastAPI, db: PrefectDBInterface) -> None:
    run = await seed_flow_run(db=db, state_type=StateType.COMPLETED, start_time=days_ago(61), end_time=days_ago(60))

    async with _client(app) as client:
        longer = await client.post(CLEANUP_URL, json={"days_to_keep": 90})
        assert longer.status_code == 202
        finished = await _finished_job(client=client, job_id=longer.json()["id"])
        assert finished["state"] == "completed"
        assert await _flow_run_ids(db=db) == {run.id}

        equal = await client.post(CLEANUP_URL, json={"days_to_keep": 30})
        assert equal.status_code == 202
        finished = await _finished_job(client=client, job_id=equal.json()["id"])
        assert finished["deleted_runs"] == 1
        assert await _flow_run_ids(db=db) == set()


async def test_different_retention_cannot_join_or_raise_the_rewrite_of_a_running_cleanup(
    app: FastAPI, db: PrefectDBInterface
) -> None:
    rewriter = RecordingRewriter(spaces=SPACES, locked=LOCKED, pause_at_call=1)
    _rewrite_through(app=app, db=db, rewriter=rewriter)

    async with _client(app) as client:
        first = await client.post(CLEANUP_URL, json={})
        await rewriter.wait_until_paused()
        second = await client.post(CLEANUP_URL, json={"days_to_keep": 90, "rewrite": "if_freed"})
        rewriter.resume()
        finished = await _finished_job(client=client, job_id=first.json()["id"])

    assert second.status_code == 409
    assert (finished["state"], finished["rewrite"]) == ("completed", "never")


async def test_a_running_cleanup_with_the_same_shorter_retention_is_followed_without_confirmation(
    app: FastAPI, db: PrefectDBInterface
) -> None:
    """Asking again for the retention of the running cleanup returns that cleanup, which takes the stronger rewrite."""
    rewriter = RecordingRewriter(spaces=SPACES, locked=LOCKED, pause_at_call=1)
    _rewrite_through(app=app, db=db, rewriter=rewriter)

    async with _client(app) as client:
        first = await client.post(CLEANUP_URL, json={"days_to_keep": 7, "confirm_shorter_retention": True})
        await rewriter.wait_until_paused()
        second = await client.post(CLEANUP_URL, json={"days_to_keep": 7, "rewrite": "if_freed"})
        rewriter.resume()
        finished = await _finished_job(client=client, job_id=first.json()["id"])

    assert (second.status_code, second.json()) == (202, first.json() | {"rewrite": "if_freed"})
    assert (finished["state"], finished["rewrite"]) == ("completed", "if_freed")


async def test_a_running_cleanup_does_not_confirm_another_shorter_retention(
    app: FastAPI, db: PrefectDBInterface
) -> None:
    """A retention shorter than the configured one needs its own confirmation while a cleanup with another one runs."""
    rewriter = RecordingRewriter(spaces=SPACES, locked=LOCKED, pause_at_call=1)
    _rewrite_through(app=app, db=db, rewriter=rewriter)

    async with _client(app) as client:
        first = await client.post(CLEANUP_URL, json={"days_to_keep": 7, "confirm_shorter_retention": True})
        await rewriter.wait_until_paused()
        shorter = await client.post(CLEANUP_URL, json={"days_to_keep": 3, "rewrite": "if_freed"})
        rewriter.resume()
        finished = await _finished_job(client=client, job_id=first.json()["id"])

    assert shorter.status_code == 428
    assert (finished["state"], finished["rewrite"]) == ("completed", "never")


async def test_override_cannot_bypass_vacuum_switch_or_retention_limits(app: FastAPI, db: PrefectDBInterface) -> None:
    old = await _seed_old_run(db=db)
    async with _client(app) as client:
        for days in (0, 366, 1.5, True):
            invalid = await client.post(CLEANUP_URL, json={"days_to_keep": days, "confirm_shorter_retention": True})
            assert invalid.status_code == 422
        with temporary_settings(updates={"server.services.db_vacuum.enabled": {"events"}}):
            disabled = await client.post(CLEANUP_URL, json={"days_to_keep": 1, "confirm_shorter_retention": True})
            assert disabled.status_code == 403
    assert await _flow_run_ids(db=db) == {old}
