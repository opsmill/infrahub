from __future__ import annotations

import json
import re
import time
from subprocess import CalledProcessError  # noqa: S404 - the error a failed command in a container raises
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from infrahub_sdk.testing.docker import TestInfrahubDockerClient

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub_testcontainers.container import InfrahubDockerCompose

pytestmark = pytest.mark.shard_a

OLD_RUNS = 300
SCENARIO_DELETED_RUNS = 8
TASK_HISTORY_TABLES = ("flow_run", "flow_run_state", "task_run", "task_run_state", "log", "artifact")
ACTIVITY_LOG_TABLES = ("events", "event_resources")
LOG_LOCK_HOLDER = "task-history-cleanup-test-log-lock"
TASK_RUN_LOCK_HOLDER = "task-history-cleanup-test-task-run-lock"
# A key of the test's own, so a cleanup that another test runs on the shared stack never holds it.
ADVISORY_LOCK_KEY = int.from_bytes(b"locktest", byteorder="big")
# Each check waits one interval for its answer, so this is long enough for a slow answer on a busy runner.
LOCK_CHECK_INTERVAL_SECONDS = 3
# Several check intervals, so that a check that does not find the held lock shows before the session ends.
LOCK_HELD_SECONDS = 10
LOCK_LOST_WAIT_SECONDS = 15
# Long enough to outwait autovacuum and Prefect's own writes, far shorter than the hold on the locked table.
REWRITE_LOCK_TIMEOUT_SECONDS = 5
REWRITE_TIME_LIMIT_MILLISECONDS = 60_000
# Far shorter than any rewrite takes, so the rewrite is always stopped.
TOO_SHORT_TIME_LIMIT_MILLISECONDS = 1
OLD_RUN_AGE_DAYS = 35
# A day no other old run of the test ends on, so the delete of that day reaches only the run whose task run is locked.
LOCKED_RUN_AGE_DAYS = 38
# Far shorter than the hold on the task run, so the test does not wait the minute that a cleanup allows.
DELETE_LOCK_TIMEOUT_SECONDS = 2
RECENT_RUN_AGE_DAYS = 5
# Far more rows than the stack's own runs hold, so their freed space is most of the runs table whatever ran before.
RUNS_DELETED_BEFORE_THE_CLEANUP = 2000
# Inserted after the deleted runs, so that a vacuum cannot cut the space they freed off the end of the table.
RUNS_AFTER_THE_DELETED_ONES = 20
# Small enough that a runs table of the test's inserted runs is measured from a sample of its pages.
EXACT_MEASURE_PAGES = 100
REFUSE_REWRITE_FUNCTION = "task_history_cleanup_test_refuse_rewrite"
REFUSE_REWRITE_INDEX = "task_history_cleanup_test_refuse_rewrite_index"
REFUSED_REWRITE_LOG_NAME = "task-history-cleanup-test-refused-rewrite"
# The bytes a filler log takes, roughly, so that the fillers can outweigh whatever the log table already holds.
FILLER_LOG_BYTES = 600

# Only the task manager container reaches its database; the image ships the test helpers under /source/backend.
_SEED_SCRIPT = f"""
import asyncio, json, sys
sys.path.insert(0, "/source/backend")
from prefect.server.database import provide_database_interface
from tests.helpers.task_manager_seed import seed_task_history

async def main():
    seeded = await seed_task_history(db=provide_database_interface(), old_runs={OLD_RUNS})
    print(json.dumps({{"kept": seeded.kept.to_json(), "deleted": seeded.deleted.to_json()}}))

asyncio.run(main())
"""

_READ_SCRIPT = """
import asyncio, json, sys
sys.path.insert(0, "/source/backend")
from prefect.server.database import provide_database_interface
from tests.helpers.task_manager_seed import read_task_history_ids

async def main():
    print(json.dumps((await read_task_history_ids(db=provide_database_interface())).to_json()))

asyncio.run(main())
"""

# A cleanup that rewrites the given tables only, so the outcome does not depend on what else the stack stored.
_CLEANUP_OF_TABLES_SCRIPT = f"""
import asyncio, sys
from datetime import UTC, datetime, timedelta
sys.path.insert(0, "/source/backend")
from prefect.server.database import provide_database_interface
from prefect.server.utilities.database import get_max_query_parameters
from infrahub.prefect_server.task_history import PostgresTableRewriter, TaskHistoryCleanup, TaskHistoryTables
from infrahub.prefect_server.task_history_models import CleanupJob, CleanupJobState, CleanupRewrite

async def main(time_limit_milliseconds, tables):
    db = provide_database_interface()
    job = CleanupJob(
        id="tables-of-the-test",
        state=CleanupJobState.RUNNING,
        rewrite=CleanupRewrite.IF_FREED,
        cutoff=datetime.now(UTC) - timedelta(days=30),
    )
    cleanup = TaskHistoryCleanup(
        tables=TaskHistoryTables(
            db=db, ids_per_statement=get_max_query_parameters(), lock_timeout=timedelta(minutes=1)
        ),
        rewriter=PostgresTableRewriter(
            db=db,
            tables=tables,
            exact_measure_pages={EXACT_MEASURE_PAGES},
            lock_timeout=timedelta(seconds={REWRITE_LOCK_TIMEOUT_SECONDS}),
            retries=0,
            retry_pause=timedelta(0),
            time_limit=timedelta(milliseconds=time_limit_milliseconds),
            pause_factor=0,
            max_pause=timedelta(0),
        ),
        runs_per_transaction=1000,
    )
    await cleanup.delete(job=job)
    await cleanup.rewrite(job=job, mode=job.rewrite)
    print(job.model_dump_json())

asyncio.run(main(time_limit_milliseconds=int(sys.argv[1]), tables=tuple(sys.argv[2:])))
"""

_INSERT_FILLER_LOGS_SCRIPT = """
import asyncio, sys
from datetime import UTC, datetime
import sqlalchemy as sa
from prefect.server.database import provide_database_interface

async def main(name, logs):
    db = provide_database_interface()
    now = datetime.now(UTC)
    row = {"name": name, "level": 20, "message": "x" * 500, "timestamp": now}
    async with db.session_context(begin_transaction=True) as session:
        await session.execute(sa.insert(db.Log), [row] * logs)
    print(logs)

asyncio.run(main(name=sys.argv[1], logs=int(sys.argv[2])))
"""

_SEED_LOCKED_RUN_SCRIPT = f"""
import asyncio, json, sys
from datetime import timedelta
sys.path.insert(0, "/source/backend")
from prefect.server.database import provide_database_interface
from prefect.server.schemas.states import StateType
from tests.helpers.task_manager_seed import days_ago, seed_flow_run

async def main():
    end_time = days_ago({LOCKED_RUN_AGE_DAYS})
    run = await seed_flow_run(
        db=provide_database_interface(),
        state_type=StateType.COMPLETED,
        start_time=end_time - timedelta(hours=1),
        end_time=end_time,
    )
    print(json.dumps({{"run": str(run.id), "task_run": str(run.task_run_ids[0]), "day": end_time.date().isoformat()}}))

asyncio.run(main())
"""

# Reads the lock timeout back on a pooled connection, which would keep a lock timeout set for the delete's whole session.
_DELETE_DAY_SCRIPT = """
import asyncio, json, sys
from datetime import UTC, date, datetime, time, timedelta
import sqlalchemy as sa
sys.path.insert(0, "/source/backend")
from prefect.server.database import provide_database_interface
from prefect.server.utilities.database import get_max_query_parameters
from infrahub.prefect_server.task_history import RunsLockedError, TaskHistoryTables

async def main(day, lock_timeout):
    db = provide_database_interface()
    tables = TaskHistoryTables(db=db, ids_per_statement=get_max_query_parameters(), lock_timeout=lock_timeout)
    ended_from = datetime.combine(day, time(0), tzinfo=UTC)
    try:
        deleted = await tables.delete_runs(ended_from=ended_from, ended_before=ended_from + timedelta(days=1), limit=1000)
        result = ["deleted", deleted]
    except RunsLockedError as exc:
        result = [type(exc).__name__, exc.message]
    async with db.session_context() as session:
        result.append(await session.scalar(sa.text("SHOW lock_timeout")))
    print(json.dumps(result))

asyncio.run(main(day=date.fromisoformat(sys.argv[1]), lock_timeout=timedelta(seconds=float(sys.argv[2]))))
"""

_TASK_HISTORY_SIZE_SCRIPT = """
import asyncio, json
import httpx

async def main():
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.get("http://localhost:4200/api/infrahub/task-history/size")
        response.raise_for_status()
    print(json.dumps(response.json()))

asyncio.run(main())
"""

# Plain SQL through Prefect's own tables, so the script also runs in an image of an earlier cleanup.
_INSERT_RUNS_SCRIPT = """
import asyncio, sys
from datetime import UTC, datetime, timedelta
from uuid import uuid4
import sqlalchemy as sa
from prefect.server.database import provide_database_interface
from prefect.server.schemas.states import StateType

async def main(runs, ended_days_ago):
    db = provide_database_interface()
    flow_id = uuid4()
    end_time = datetime.now(UTC) - timedelta(days=ended_days_ago)
    async with db.session_context(begin_transaction=True) as session:
        await session.execute(sa.insert(db.Flow).values(id=flow_id, name=f"flow-{flow_id}"))
        await session.execute(
            sa.insert(db.FlowRun),
            [
                {
                    "flow_id": flow_id,
                    "state_type": StateType.COMPLETED,
                    "state_name": "Completed",
                    "start_time": end_time - timedelta(hours=1),
                    "end_time": end_time,
                }
                for _ in range(runs)
            ],
        )
    print(flow_id)

asyncio.run(main(runs=int(sys.argv[1]), ended_days_ago=int(sys.argv[2])))
"""

_ADVISORY_LOCK_SCRIPT = f"""
import asyncio, json, sys
from datetime import timedelta
sys.path.insert(0, "/source/backend")
from prefect.server.database import provide_database_interface
from infrahub.prefect_server.task_history import PostgresAdvisoryLock

async def main():
    db = provide_database_interface()
    first, second, third = (
        PostgresAdvisoryLock(db=db, key={ADVISORY_LOCK_KEY}, check_interval=timedelta(seconds=30)) for _ in range(3)
    )
    acquired = [await first.try_acquire(), await second.try_acquire()]
    await first.release()
    acquired.append(await second.try_acquire())
    await second.release()
    acquired.append(await third.try_acquire())
    await third.release()
    print(json.dumps(acquired))

asyncio.run(main())
"""

# Ends the lock's session from a second connection, as an administrator, an idle timeout or a failover does.
_LOST_LOCK_SCRIPT = """
import asyncio, json, sys
from datetime import timedelta
import sqlalchemy as sa
sys.path.insert(0, "/source/backend")
from prefect.server.database import provide_database_interface
from infrahub.prefect_server.task_history import PostgresAdvisoryLock

async def main(key, check_interval, held_seconds, lost_wait_seconds):
    db = provide_database_interface()
    lock = PostgresAdvisoryLock(db=db, key=key, check_interval=check_interval)
    result = {"acquired": await lock.try_acquire()}
    lost = asyncio.ensure_future(lock.wait_lost())
    await asyncio.sleep(held_seconds)
    result["lost_while_held"] = lost.done()
    engine = await db.engine()
    async with engine.connect() as connection:
        await connection.execute(
            sa.text(
                "SELECT pg_terminate_backend(pid) FROM pg_locks "
                "WHERE locktype = 'advisory' AND classid = :high AND objid = :low AND objsubid = 1"
            ),
            {"high": key >> 32, "low": key & 0xFFFFFFFF},
        )
    try:
        await asyncio.wait_for(lost, timeout=lost_wait_seconds)
        result["lost_after_terminate"] = True
    except TimeoutError:
        result["lost_after_terminate"] = False
    await lock.release()
    fresh = PostgresAdvisoryLock(db=db, key=key, check_interval=check_interval)
    result["taken_after"] = await fresh.try_acquire()
    await fresh.release()
    print(json.dumps(result))

asyncio.run(
    main(
        key=int(sys.argv[1]),
        check_interval=timedelta(seconds=float(sys.argv[2])),
        held_seconds=float(sys.argv[3]),
        lost_wait_seconds=float(sys.argv[4]),
    )
)
"""

# Stops forwarding the lock's traffic through a proxy, as a lost network or a server that stops answering does.
_SILENT_LOCK_SCRIPT = """
import asyncio, json, sys
from datetime import timedelta
import sqlalchemy as sa
from sqlalchemy.engine import make_url
sys.path.insert(0, "/source/backend")
from prefect.server.database import PrefectDBInterface, provide_database_interface
from prefect.server.database.configurations import AsyncPostgresConfiguration
from infrahub.prefect_server.task_history import PostgresAdvisoryLock

async def main(key, check_interval, held_seconds, lost_wait_seconds):
    db = provide_database_interface()
    url = make_url(db.database_config.connection_url)
    silent = asyncio.Event()

    async def forward(reader, writer):
        while data := await reader.read(65536):
            if not silent.is_set():
                writer.write(data)
                await writer.drain()

    async def tunnel(client_reader, client_writer):
        server_reader, server_writer = await asyncio.open_connection(url.host, url.port or 5432)
        await asyncio.gather(
            forward(client_reader, server_writer), forward(server_reader, client_writer), return_exceptions=True
        )

    proxy = await asyncio.start_server(tunnel, "127.0.0.1", 0)
    proxied_url = url.set(host="127.0.0.1", port=proxy.sockets[0].getsockname()[1])
    proxied = PrefectDBInterface(
        database_config=AsyncPostgresConfiguration(connection_url=proxied_url.render_as_string(hide_password=False)),
        query_components=db.queries,
        orm=db.orm,
    )
    lock = PostgresAdvisoryLock(db=proxied, key=key, check_interval=check_interval)
    result = {"acquired": await lock.try_acquire()}
    lost = asyncio.ensure_future(lock.wait_lost())
    await asyncio.sleep(held_seconds)
    result["lost_while_answering"] = lost.done()
    silent.set()
    try:
        await asyncio.wait_for(lost, timeout=lost_wait_seconds)
        result["lost_after_silence"] = True
    except TimeoutError:
        result["lost_after_silence"] = False
    try:
        await asyncio.wait_for(lock.release(), timeout=lost_wait_seconds)
        result["released"] = True
    except TimeoutError:
        result["released"] = False
    # The server still holds the lock for the silenced session, so the test ends that session as an administrator would.
    engine = await db.engine()
    async with engine.connect() as connection:
        await connection.execute(
            sa.text(
                "SELECT pg_terminate_backend(pid) FROM pg_locks "
                "WHERE locktype = 'advisory' AND classid = :high AND objid = :low AND objsubid = 1"
            ),
            {"high": key >> 32, "low": key & 0xFFFFFFFF},
        )
    proxy.close()
    print(json.dumps(result))

asyncio.run(
    main(
        key=int(sys.argv[1]),
        check_interval=timedelta(seconds=float(sys.argv[2])),
        held_seconds=float(sys.argv[3]),
        lost_wait_seconds=float(sys.argv[4]),
    )
)
"""

# The queries below interpolate only this module's constants, so S608 has no input to guard against.
_TABLE_NAMES = f"ARRAY[{', '.join(f"'{table}'" for table in TASK_HISTORY_TABLES)}]"
_SIZE_QUERY = f"SELECT sum(pg_total_relation_size(name::regclass)) FROM unnest({_TABLE_NAMES}) AS name"  # noqa: S608
_ALL_TABLE_NAMES = f"ARRAY[{', '.join(f"'{table}'" for table in TASK_HISTORY_TABLES + ACTIVITY_LOG_TABLES)}]"
_FILE_NODES_QUERY = (
    f"SELECT relname || '=' || relfilenode FROM pg_class WHERE relkind = 'r' AND relname = ANY({_ALL_TABLE_NAMES})"  # noqa: S608
)
_LOG_LOCK_QUERY = (
    "SELECT count(*) FROM pg_locks JOIN pg_stat_activity USING (pid) "  # noqa: S608
    f"WHERE application_name = '{LOG_LOCK_HOLDER}' AND relation = 'log'::regclass AND granted"
)
_RELEASE_LOG_LOCK_QUERY = (
    f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = '{LOG_LOCK_HOLDER}'"  # noqa: S608
)
# A session takes a transaction id only once it locks a row, so the lock on its own id shows that the row is locked.
_TASK_RUN_LOCK_QUERY = (
    "SELECT count(*) FROM pg_locks JOIN pg_stat_activity USING (pid) "  # noqa: S608
    f"WHERE application_name = '{TASK_RUN_LOCK_HOLDER}' AND locktype = 'transactionid' AND granted"
)
_RELEASE_TASK_RUN_LOCK_QUERY = (
    f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = '{TASK_RUN_LOCK_HOLDER}'"  # noqa: S608
)
# A VACUUM FULL evaluates the index expression as it rebuilds the index, and only that statement makes it raise.
_REFUSE_LOG_REWRITE_QUERIES = (
    (
        f"CREATE FUNCTION {REFUSE_REWRITE_FUNCTION}(value text) RETURNS integer LANGUAGE plpgsql IMMUTABLE AS $$ "
        "BEGIN IF current_query() ILIKE 'VACUUM FULL%' THEN RAISE EXCEPTION 'the test refuses this rewrite'; END IF; "
        "RETURN 0; END $$",
        "CREATE FUNCTION",
    ),
    (f"CREATE INDEX {REFUSE_REWRITE_INDEX} ON log ({REFUSE_REWRITE_FUNCTION}(name))", "CREATE INDEX"),
    (
        "INSERT INTO log (name, level, message, timestamp) "  # noqa: S608
        f"VALUES ('{REFUSED_REWRITE_LOG_NAME}', 20, 'kept', now())",
        "INSERT 0 1",
    ),
)
_ALLOW_LOG_REWRITE_QUERIES = (
    f"DELETE FROM log WHERE name = '{REFUSED_REWRITE_LOG_NAME}'",  # noqa: S608
    f"DROP INDEX IF EXISTS {REFUSE_REWRITE_INDEX}",
    f"DROP FUNCTION IF EXISTS {REFUSE_REWRITE_FUNCTION}(text)",
)

_DELETED_RUNS = re.compile(r"Deleted (?P<count>\d+) runs that ended before \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC")
_REWRITE_OUTCOMES = {
    "rewritten": re.compile(r"Rewrote (?P<tables>.+)$"),
    "mostly_live": re.compile(
        r"Left (?P<tables>.+) as they are, because their live rows hold at least half of their disk space$"
    ),
    "not_rewritten": re.compile(r"Did not rewrite (?P<tables>.+), which stayed locked by other sessions$"),
    "timed_out": re.compile(
        r"Did not rewrite (?P<tables>.+), whose rewrite took longer than its time limit and was stopped$"
    ),
    "failed": re.compile(
        r"Did not rewrite (?P<tables>.+), whose rewrite failed with a database error; "
        r"the task manager log has the details$"
    ),
}


def _run_in_container(compose: InfrahubDockerCompose, service: str, command: list[str]) -> str:
    """Run the command in the service's container, returning its standard output.

    Raises:
        CalledProcessError: When the command fails, noting what it printed.

    """
    try:
        stdout, _, _ = compose.exec_in_container(command=command, service_name=service)
    except CalledProcessError as exc:
        exc.add_note(f"stdout:\n{exc.stdout.decode()}\nstderr:\n{exc.stderr.decode()}")
        raise
    return stdout


def _python_in_task_manager(compose: InfrahubDockerCompose, script: str, arguments: tuple[str, ...] = ()) -> str:
    stdout = _run_in_container(compose=compose, service="task-manager", command=["python", "-c", script, *arguments])
    return stdout.strip().splitlines()[-1]


def _insert_finished_runs(compose: InfrahubDockerCompose, runs: int, ended_days_ago: int) -> str:
    """Insert finished top-level runs of a flow of their own, returning the id of that flow."""
    return _python_in_task_manager(
        compose=compose, script=_INSERT_RUNS_SCRIPT, arguments=(str(runs), str(ended_days_ago))
    )


def _clean_tables(
    compose: InfrahubDockerCompose,
    tables: tuple[str, ...],
    time_limit_milliseconds: int = REWRITE_TIME_LIMIT_MILLISECONDS,
) -> dict[str, Any]:
    """Run a cleanup that rewrites each of the tables that is mostly free space, returning the job once it ended."""
    job: dict[str, Any] = json.loads(
        _python_in_task_manager(
            compose=compose,
            script=_CLEANUP_OF_TABLES_SCRIPT,
            arguments=(str(time_limit_milliseconds), *tables),
        )
    )
    return job


def _free_most_of_the_runs_table(compose: InfrahubDockerCompose) -> None:
    """Insert and delete far more runs than the stack stores, ahead of a few kept runs that a vacuum cannot cut off."""
    old_flow = _insert_finished_runs(
        compose=compose, runs=RUNS_DELETED_BEFORE_THE_CLEANUP, ended_days_ago=OLD_RUN_AGE_DAYS
    )
    _insert_finished_runs(compose=compose, runs=RUNS_AFTER_THE_DELETED_ONES, ended_days_ago=RECENT_RUN_AGE_DAYS)
    deleted = _query_task_manager_database(
        compose=compose,
        query=f"DELETE FROM flow_run WHERE flow_id = '{old_flow}'",  # noqa: S608 - a flow id the test inserted
    )
    assert deleted == [f"DELETE {RUNS_DELETED_BEFORE_THE_CLEANUP}"]


def _free_most_of_the_log_table(compose: InfrahubDockerCompose) -> None:
    """Insert filler logs that take three times the space the log table already takes, and delete all but the last one.

    The kept log is stored after the deleted ones, so a vacuum cannot cut the space they freed off the end of the table.
    """
    [log_bytes] = _query_task_manager_database(compose=compose, query="SELECT pg_relation_size('log')")
    logs = max(1000, 3 * int(log_bytes) // FILLER_LOG_BYTES)
    name = f"task-history-cleanup-test-filler-{uuid4()}"
    _python_in_task_manager(compose=compose, script=_INSERT_FILLER_LOGS_SCRIPT, arguments=(name, str(logs + 1)))
    deleted = _query_task_manager_database(
        compose=compose,
        query=f"DELETE FROM log WHERE name = '{name}' AND ctid < (SELECT max(ctid) FROM log WHERE name = '{name}')",  # noqa: S608 - a name of the test's own
    )
    assert deleted == [f"DELETE {logs}"]


def _rewrite_outcomes(stdout: str) -> dict[str, list[str]]:
    """The tables each rewrite line of the command names, by outcome."""
    outcomes: dict[str, list[str]] = {outcome: [] for outcome in _REWRITE_OUTCOMES}
    for line in stdout.splitlines():
        for outcome, pattern in _REWRITE_OUTCOMES.items():
            if match := pattern.search(line.strip()):
                outcomes[outcome].extend(match["tables"].split(", "))
    return outcomes


def _query_task_manager_database(compose: InfrahubDockerCompose, query: str) -> list[str]:
    stdout = _run_in_container(
        compose=compose,
        service="task-manager-db",
        command=["psql", "--username=postgres", "--dbname=prefect", "--tuples-only", "--no-align", "-c", query],
    )
    return stdout.strip().splitlines()


def _task_history_size(compose: InfrahubDockerCompose) -> int:
    [size] = _query_task_manager_database(compose=compose, query=_SIZE_QUERY)
    return int(size)


def _file_nodes(compose: InfrahubDockerCompose) -> dict[str, str]:
    """The file each task history table is stored in, which a rewrite replaces."""
    return dict(line.split("=") for line in _query_task_manager_database(compose=compose, query=_FILE_NODES_QUERY))


def _ids_by_table(ids: dict[str, list[str]]) -> dict[str, set[str]]:
    return {table: set(values) for table, values in ids.items()}


def _start_holding_session(compose: InfrahubDockerCompose, holder: str, statements: str) -> None:
    """Run the statements in the background, in a database session named after the holder."""
    compose._run_command(
        cmd=[
            *compose.compose_command_property,
            "exec",
            "--detach",
            "-T",
            "--env",
            f"PGAPPNAME={holder}",
            "task-manager-db",
            "psql",
            "--username=postgres",
            "--dbname=prefect",
            "-c",
            statements,
        ]
    )


def _wait_until_held(compose: InfrahubDockerCompose, holder: str, held_query: str) -> None:
    """Wait until the query counts the one lock that the holder's session takes.

    Raises:
        TimeoutError: When the lock does not show within a minute.

    """
    deadline = time.monotonic() + 60
    while _query_task_manager_database(compose=compose, query=held_query) != ["1"]:
        if time.monotonic() > deadline:
            raise TimeoutError(f"{holder} did not take its lock within 60 seconds")
        time.sleep(0.5)


class TestTaskHistoryCleanup(TestInfrahubDockerClient):
    @pytest.fixture
    def log_table_locked(
        self,
        infrahub_app: dict[str, int],
        infrahub_compose: InfrahubDockerCompose,
    ) -> Iterator[None]:
        """The log table locked by another session until the test ends, in a mode that a rewrite waits for.

        Raises:
            TimeoutError: When the lock does not show within a minute.

        """
        _start_holding_session(
            compose=infrahub_compose,
            holder=LOG_LOCK_HOLDER,
            statements="BEGIN; LOCK TABLE log IN ACCESS SHARE MODE; SELECT pg_sleep(600); COMMIT;",
        )
        # The session outlives a failed wait as well, holding the lock for minutes unless it is ended.
        try:
            _wait_until_held(compose=infrahub_compose, holder=LOG_LOCK_HOLDER, held_query=_LOG_LOCK_QUERY)
            yield
        finally:
            _query_task_manager_database(compose=infrahub_compose, query=_RELEASE_LOG_LOCK_QUERY)

    @pytest.fixture
    def old_run_with_a_task_run_locked(
        self,
        infrahub_app: dict[str, int],
        infrahub_compose: InfrahubDockerCompose,
    ) -> Iterator[dict[str, str]]:
        """An old run whose first task run another session keeps locked until the test ends, after which it is deleted.

        Raises:
            TimeoutError: When the lock does not show within a minute.

        """
        run: dict[str, str] = json.loads(
            _python_in_task_manager(compose=infrahub_compose, script=_SEED_LOCKED_RUN_SCRIPT)
        )
        try:
            _start_holding_session(
                compose=infrahub_compose,
                holder=TASK_RUN_LOCK_HOLDER,
                statements=(
                    f"BEGIN; SELECT 1 FROM task_run WHERE id = '{run['task_run']}' FOR UPDATE; "  # noqa: S608 - an id the test seeded
                    "SELECT pg_sleep(600); COMMIT;"
                ),
            )
            _wait_until_held(compose=infrahub_compose, holder=TASK_RUN_LOCK_HOLDER, held_query=_TASK_RUN_LOCK_QUERY)
            yield run
        finally:
            _query_task_manager_database(compose=infrahub_compose, query=_RELEASE_TASK_RUN_LOCK_QUERY)
            _query_task_manager_database(
                compose=infrahub_compose,
                query=f"DELETE FROM flow_run WHERE id = '{run['run']}'",  # noqa: S608 - an id the test seeded
            )

    @pytest.fixture
    def log_rewrite_refused(
        self,
        infrahub_app: dict[str, int],
        infrahub_compose: InfrahubDockerCompose,
    ) -> Iterator[None]:
        """Each rewrite of the log table rejected by the database with an error until the test ends.

        The log row it adds gives the rewrite a value of the refusing index to evaluate, whatever the table held before.
        """
        try:
            for query, status in _REFUSE_LOG_REWRITE_QUERIES:
                assert _query_task_manager_database(compose=infrahub_compose, query=query) == [status]
            yield
        finally:
            for query in _ALLOW_LOG_REWRITE_QUERIES:
                _query_task_manager_database(compose=infrahub_compose, query=query)

    def test_the_task_manager_measures_the_disk_space_of_the_task_history(
        self,
        infrahub_app: dict[str, int],
        infrahub_compose: InfrahubDockerCompose,
    ) -> None:
        """The task manager answers the disk space of the task history tables as Postgres measures it, and the old runs."""
        # Only writes happen on the stack meanwhile, and they only grow the tables before anything is deleted.
        before = _task_history_size(compose=infrahub_compose)
        answer = json.loads(_python_in_task_manager(compose=infrahub_compose, script=_TASK_HISTORY_SIZE_SCRIPT))
        after = _task_history_size(compose=infrahub_compose)

        assert before <= answer["size"] <= after
        # A new stack holds no run that ended more than 30 days ago, and its vacuum switch turns on flow_runs.
        assert (answer["old_runs"], answer["old_runs_limit_reached"], answer["deletion_off_reason"]) == (0, False, None)

    def test_flush_flow_runs_with_rewrite_deletes_the_old_task_history_and_reports_each_table(
        self,
        infrahub_app: dict[str, int],
        infrahub_compose: InfrahubDockerCompose,
    ) -> None:
        """On Postgres the command deletes old finished runs with their children, keeps the rest, and reports every table."""
        seeded = json.loads(_python_in_task_manager(compose=infrahub_compose, script=_SEED_SCRIPT))
        kept, deleted = _ids_by_table(ids=seeded["kept"]), _ids_by_table(ids=seeded["deleted"])

        stdout = _run_in_container(
            compose=infrahub_compose,
            service="infrahub-server",
            command=["env", "COLUMNS=500", "infrahub", "tasks", "flush", "flow-runs", "--rewrite"],
        )

        remaining = _ids_by_table(
            ids=json.loads(_python_in_task_manager(compose=infrahub_compose, script=_READ_SCRIPT))
        )
        reported = [table for tables in _rewrite_outcomes(stdout=stdout).values() for table in tables]
        assert {table: remaining[table] & (kept[table] | deleted[table]) for table in kept} == kept
        assert len(deleted["flow_runs"]) == OLD_RUNS + SCENARIO_DELETED_RUNS
        assert [int(match["count"]) for match in _DELETED_RUNS.finditer(stdout)] == [OLD_RUNS + SCENARIO_DELETED_RUNS]
        assert sorted(reported) == sorted(TASK_HISTORY_TABLES + ACTIVITY_LOG_TABLES)

    def test_a_cleanup_rewrites_a_table_freed_before_it_started_and_leaves_a_mostly_live_one(
        self,
        infrahub_app: dict[str, int],
        infrahub_compose: InfrahubDockerCompose,
    ) -> None:
        """A cleanup returns the space of runs deleted before it, as at a restart, and leaves a mostly live table alone.

        Both tables are measured from a sample of their pages when they hold more pages than the test allows, and the
        statistics of the rewritten table are refreshed.
        """
        _free_most_of_the_runs_table(compose=infrahub_compose)
        # Packs the events, so that whatever was deleted from them before does not count as free space.
        compacted = _query_task_manager_database(compose=infrahub_compose, query="VACUUM FULL events")
        file_nodes_before = _file_nodes(compose=infrahub_compose)
        [started] = _query_task_manager_database(compose=infrahub_compose, query="SELECT now()")

        job = _clean_tables(compose=infrahub_compose, tables=("flow_run", "events"))

        file_nodes_after = _file_nodes(compose=infrahub_compose)
        analyzed = _query_task_manager_database(
            compose=infrahub_compose,
            query=f"SELECT relname FROM pg_stat_user_tables WHERE last_analyze > '{started}' ORDER BY relname",  # noqa: S608 - a time the database returned
        )
        assert compacted == ["VACUUM"]
        assert (job["rewritten"], job["mostly_live"], job["not_rewritten"]) == (["flow_run"], ["events"], [])
        assert {table for table in file_nodes_before if file_nodes_after[table] != file_nodes_before[table]} == {
            "flow_run"
        }
        assert analyzed == ["flow_run"]

    def test_the_cleanup_lock_has_one_holder_at_a_time_until_it_is_released(
        self,
        infrahub_app: dict[str, int],
        infrahub_compose: InfrahubDockerCompose,
    ) -> None:
        """A second lock on the key is refused while the first holds it, and taken once the holder releases it."""
        acquired = json.loads(_python_in_task_manager(compose=infrahub_compose, script=_ADVISORY_LOCK_SCRIPT))

        assert acquired == [True, False, True, True]

    def test_a_cleanup_lock_whose_session_ends_is_reported_lost(
        self,
        infrahub_app: dict[str, int],
        infrahub_compose: InfrahubDockerCompose,
    ) -> None:
        """The lock is reported lost only once its session ends, and is then free to take."""
        result = json.loads(
            _python_in_task_manager(
                compose=infrahub_compose,
                script=_LOST_LOCK_SCRIPT,
                arguments=(
                    str(ADVISORY_LOCK_KEY),
                    str(LOCK_CHECK_INTERVAL_SECONDS),
                    str(LOCK_HELD_SECONDS),
                    str(LOCK_LOST_WAIT_SECONDS),
                ),
            )
        )

        assert result == {"acquired": True, "lost_while_held": False, "lost_after_terminate": True, "taken_after": True}

    def test_a_cleanup_lock_whose_session_stops_answering_is_reported_lost_and_released(
        self,
        infrahub_app: dict[str, int],
        infrahub_compose: InfrahubDockerCompose,
    ) -> None:
        """A check that gets no answer within the interval reports the lock lost, and the release does not wait for one."""
        result = json.loads(
            _python_in_task_manager(
                compose=infrahub_compose,
                script=_SILENT_LOCK_SCRIPT,
                arguments=(
                    str(ADVISORY_LOCK_KEY),
                    str(LOCK_CHECK_INTERVAL_SECONDS),
                    str(LOCK_HELD_SECONDS),
                    str(LOCK_LOST_WAIT_SECONDS),
                ),
            )
        )

        assert result == {"acquired": True, "lost_while_answering": False, "lost_after_silence": True, "released": True}

    @pytest.mark.usefixtures("log_table_locked")
    def test_a_table_locked_past_the_lock_timeout_is_left_out_of_the_rewrite(
        self, infrahub_compose: InfrahubDockerCompose
    ) -> None:
        """A freed table kept locked past the lock timeout is reported not rewritten, and the next table is rewritten."""
        _free_most_of_the_log_table(compose=infrahub_compose)
        _free_most_of_the_runs_table(compose=infrahub_compose)
        file_nodes_before = _file_nodes(compose=infrahub_compose)

        job = _clean_tables(compose=infrahub_compose, tables=("log", "flow_run"))

        file_nodes_after = _file_nodes(compose=infrahub_compose)
        assert (job["rewritten"], job["mostly_live"], job["not_rewritten"]) == (["flow_run"], [], ["log"])
        assert sorted(file_nodes_before) == sorted(TASK_HISTORY_TABLES + ACTIVITY_LOG_TABLES)
        assert {table for table in file_nodes_before if file_nodes_after[table] != file_nodes_before[table]} == {
            "flow_run"
        }

    def test_a_rewrite_past_its_time_limit_is_stopped_and_leaves_the_table_as_it_was(
        self, infrahub_compose: InfrahubDockerCompose
    ) -> None:
        """A freed table whose rewrite outlasts the time limit is reported timed out, and keeps its file."""
        _free_most_of_the_runs_table(compose=infrahub_compose)
        file_nodes_before = _file_nodes(compose=infrahub_compose)

        job = _clean_tables(
            compose=infrahub_compose,
            tables=("flow_run",),
            time_limit_milliseconds=TOO_SHORT_TIME_LIMIT_MILLISECONDS,
        )

        file_nodes_after = _file_nodes(compose=infrahub_compose)
        assert (job["rewritten"], job["not_rewritten"], job["timed_out"]) == ([], [], ["flow_run"])
        assert file_nodes_after == file_nodes_before

    @pytest.mark.usefixtures("log_rewrite_refused")
    def test_a_table_whose_rewrite_fails_is_left_as_it_was_and_the_next_one_is_rewritten(
        self, infrahub_compose: InfrahubDockerCompose
    ) -> None:
        """A table whose rewrite fails with a database error keeps its file, and the next table is rewritten."""
        _free_most_of_the_log_table(compose=infrahub_compose)
        _free_most_of_the_runs_table(compose=infrahub_compose)
        file_nodes_before = _file_nodes(compose=infrahub_compose)

        job = _clean_tables(compose=infrahub_compose, tables=("log", "flow_run"))

        file_nodes_after = _file_nodes(compose=infrahub_compose)
        assert (job["rewritten"], job["mostly_live"], job["not_rewritten"], job["timed_out"], job["failed"]) == (
            ["flow_run"],
            [],
            [],
            [],
            ["log"],
        )
        assert {table for table in file_nodes_before if file_nodes_after[table] != file_nodes_before[table]} == {
            "flow_run"
        }

    def test_a_delete_waiting_on_a_task_run_locked_elsewhere_stops_at_the_lock_timeout(
        self, infrahub_compose: InfrahubDockerCompose, old_run_with_a_task_run_locked: dict[str, str]
    ) -> None:
        """A delete that waits past its lock timeout for a task run of its runs fails naming their day, deleting nothing.

        The lock timeout holds for the delete's transaction only, so the pooled connections keep the database's own.
        """
        run = old_run_with_a_task_run_locked

        result = json.loads(
            _python_in_task_manager(
                compose=infrahub_compose,
                script=_DELETE_DAY_SCRIPT,
                arguments=(run["day"], str(DELETE_LOCK_TIMEOUT_SECONDS)),
            )
        )

        remaining = _query_task_manager_database(
            compose=infrahub_compose,
            query=f"SELECT id FROM flow_run WHERE id = '{run['run']}'",  # noqa: S608 - an id the test seeded
        )
        assert result == [
            "RunsLockedError",
            f"The runs that ended on {run['day']} stayed locked by another session for more than "
            f"{DELETE_LOCK_TIMEOUT_SECONDS} seconds, so the cleanup stopped",
            "0",
        ]
        assert remaining == [run["run"]]
