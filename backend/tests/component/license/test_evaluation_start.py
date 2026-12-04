import asyncio
from datetime import UTC, datetime, timedelta, timezone

from infrahub.core.constants import NULL_VALUE
from infrahub.core.initialization import get_root_node, reset_deployment_id
from infrahub.database import InfrahubDatabase
from infrahub.license.evaluation import EvaluationStartRepository

FIRST_START = datetime(2026, 3, 1, 9, 30, 15, 123456, tzinfo=UTC)
LATER_START = FIRST_START + timedelta(days=2, hours=3)
CONCURRENT_RECORDS = 5
CONCURRENT_ROUNDS = 3


async def _set_stored_value(db: InfrahubDatabase, value: str) -> None:
    await db.execute_query(
        query="MATCH (root:Root) SET root.evaluation_started_at = $value",
        params={"value": value},
        name="test_set_evaluation_start",
    )


async def _remove_stored_value(db: InfrahubDatabase) -> None:
    await db.execute_query(
        query="MATCH (root:Root) REMOVE root.evaluation_started_at",
        name="test_remove_evaluation_start",
    )


async def _record_in_own_session(db: InfrahubDatabase, at: datetime) -> datetime:
    async with db.start_session() as session_db:
        return await EvaluationStartRepository(db=session_db).record(at=at)


async def test_record_on_empty_root_stores_the_time(db: InfrahubDatabase, empty_database: None) -> None:
    repository = EvaluationStartRepository(db=db)

    assert await repository.get() is None
    stored = await repository.record(at=FIRST_START)

    assert stored == FIRST_START
    assert stored.tzinfo is UTC
    assert await repository.get() == FIRST_START


async def test_record_converts_an_offset_time_to_utc(db: InfrahubDatabase, empty_database: None) -> None:
    repository = EvaluationStartRepository(db=db)
    at_offset = datetime(2026, 3, 1, 11, 30, 15, 123456, tzinfo=timezone(timedelta(hours=2)))

    assert await repository.record(at=at_offset) == FIRST_START
    root = await get_root_node(db=db)
    assert root.evaluation_started_at == "2026-03-01T09:30:15.123456Z"


async def test_second_record_keeps_the_first_start(db: InfrahubDatabase, empty_database: None) -> None:
    repository = EvaluationStartRepository(db=db)

    await repository.record(at=FIRST_START)
    stored = await repository.record(at=LATER_START)

    assert stored == FIRST_START
    assert await repository.get() == FIRST_START


async def test_null_text_counts_as_empty(db: InfrahubDatabase, empty_database: None) -> None:
    await _set_stored_value(db=db, value=NULL_VALUE)
    repository = EvaluationStartRepository(db=db)

    assert await repository.get() is None
    assert await repository.record(at=FIRST_START) == FIRST_START
    assert await repository.get() == FIRST_START


async def test_concurrent_records_store_one_value(db: InfrahubDatabase, empty_database: None) -> None:
    candidates = [FIRST_START + timedelta(minutes=index) for index in range(CONCURRENT_RECORDS)]

    for _ in range(CONCURRENT_ROUNDS):
        await _remove_stored_value(db=db)

        results = await asyncio.gather(*(_record_in_own_session(db=db, at=at) for at in candidates))

        assert len(set(results)) == 1
        assert results[0] in candidates
        assert await EvaluationStartRepository(db=db).get() == results[0]


async def test_root_save_keeps_the_evaluation_start(db: InfrahubDatabase, empty_database: None) -> None:
    repository = EvaluationStartRepository(db=db)
    await repository.record(at=FIRST_START)

    root = await get_root_node(db=db)
    root.graph_version += 1
    await root.save(db=db)

    assert await repository.get() == FIRST_START
    assert (await get_root_node(db=db)).graph_version == root.graph_version


async def test_saving_a_root_loaded_before_the_record_keeps_the_evaluation_start(
    db: InfrahubDatabase, empty_database: None
) -> None:
    stale_root = await get_root_node(db=db)
    assert stale_root.evaluation_started_at is None
    repository = EvaluationStartRepository(db=db)
    await repository.record(at=FIRST_START)

    stale_root.graph_version += 1
    await stale_root.save(db=db)

    assert await repository.get() == FIRST_START


async def test_root_stored_without_the_property_reads_none(db: InfrahubDatabase, empty_database: None) -> None:
    await EvaluationStartRepository(db=db).record(at=FIRST_START)
    await _remove_stored_value(db=db)

    root = await get_root_node(db=db)

    assert root.evaluation_started_at is None
    assert await EvaluationStartRepository(db=db).get() is None


async def test_reset_deployment_id_keeps_the_evaluation_start(db: InfrahubDatabase, empty_database: None) -> None:
    repository = EvaluationStartRepository(db=db)
    await repository.record(at=FIRST_START)

    await reset_deployment_id(db=db)

    assert await repository.get() == FIRST_START
