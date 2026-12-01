from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from neo4j import READ_ACCESS, WRITE_ACCESS
from neo4j.exceptions import SessionExpired

from infrahub.core.query import QueryType
from infrahub.database import InfrahubDatabase, get_db
from infrahub.database.metrics import REFERENCE_QUERY_NAME
from infrahub.execution_priority import bind_execution_priority
from infrahub.workflows.constants import WorkflowPriority

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from neo4j import AsyncResult, AsyncSession

    from infrahub.database.load_signal import ReferenceQueryLoadTracker

NO_WRITER_MESSAGE = "Failed to obtain connection towards 'WRITE' server."


class NoWriterInfrahubDatabase(InfrahubDatabase):
    """Database whose write-mode sessions fail the way they do on a cluster that has no leader."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.opened_access_modes: list[str] = []

    def _open_session(self, access_mode: str) -> AsyncSession:
        self.opened_access_modes.append(access_mode)
        return super()._open_session(access_mode=access_mode)

    async def run_query(
        self,
        query: str,
        params: dict[str, Any] | None = None,
        name: str | None = "undefined",
        timeout_seconds: float | None = None,
    ) -> AsyncResult:
        if self.opened_access_modes[-1] == WRITE_ACCESS:
            raise SessionExpired(NO_WRITER_MESSAGE)
        return await super().run_query(query=query, params=params, name=name, timeout_seconds=timeout_seconds)


@dataclass
class FallbackCase:
    name: str
    priority: WorkflowPriority
    expected_access_modes: list[str]


FALLBACK_CASES: list[FallbackCase] = [
    FallbackCase(
        name="writer_read_priority_moves_to_a_reader",
        priority=WorkflowPriority.HIGH,
        expected_access_modes=[WRITE_ACCESS, READ_ACCESS],
    ),
    FallbackCase(
        name="other_priority_starts_on_a_reader",
        priority=WorkflowPriority.LOW,
        expected_access_modes=[READ_ACCESS],
    ),
]


@pytest.fixture
async def high_reads_on_writer_db(db: InfrahubDatabase) -> AsyncGenerator[NoWriterInfrahubDatabase]:
    driver = await get_db()
    yield NoWriterInfrahubDatabase(driver=driver, writer_read_priorities=frozenset({WorkflowPriority.HIGH}))
    await driver.close()


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FALLBACK_CASES])
async def test_read_session_runs_on_a_reader_when_no_writer_is_available(
    case: FallbackCase, high_reads_on_writer_db: NoWriterInfrahubDatabase
) -> None:
    with bind_execution_priority(case.priority):
        async with high_reads_on_writer_db.start_session(read_only=True) as dbs:
            assert isinstance(dbs, NoWriterInfrahubDatabase)
            results = await dbs.execute_query(query="RETURN 1 AS one", name="probe", type=QueryType.READ)

    assert [record["one"] for record in results] == [1]
    assert dbs.opened_access_modes == case.expected_access_modes


async def test_write_session_fails_when_no_writer_is_available(
    high_reads_on_writer_db: NoWriterInfrahubDatabase,
) -> None:
    with bind_execution_priority(WorkflowPriority.HIGH):
        async with high_reads_on_writer_db.start_session() as dbs:
            assert isinstance(dbs, NoWriterInfrahubDatabase)
            with pytest.raises(SessionExpired, match=rf"^{re.escape(NO_WRITER_MESSAGE)}$"):
                await dbs.execute_query(query="RETURN 1 AS one", name="probe", type=QueryType.READ)

    assert dbs.opened_access_modes == [WRITE_ACCESS]


async def test_reference_query_run_on_a_reader_after_the_fallback_feeds_the_stress_signal(
    high_reads_on_writer_db: NoWriterInfrahubDatabase, stress_tracker: ReferenceQueryLoadTracker
) -> None:
    with bind_execution_priority(WorkflowPriority.HIGH):
        async with high_reads_on_writer_db.start_session(read_only=True) as dbs:
            assert isinstance(dbs, NoWriterInfrahubDatabase)
            await dbs.execute_query(query="RETURN 1", name=REFERENCE_QUERY_NAME, type=QueryType.READ)

    assert dbs.opened_access_modes == [WRITE_ACCESS, READ_ACCESS]
    assert stress_tracker.sample_count() == 1
