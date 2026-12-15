from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.initialization import create_branch
from infrahub.core.template_fingerprint.models import (
    FingerprintKey,
    InsertMissingResult,
    RecordedFingerprint,
    TemplateFamily,
)
from infrahub.core.template_fingerprint.repository import TemplateFingerprintRepository
from tests.helpers.db_query_counter import CountingInfrahubDatabase

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

LABEL = TemplateFamily.DISPLAY_LABEL_JINJA2
HFID = TemplateFamily.HUMAN_FRIENDLY_ID
BLOCKED_WAIT_TIMEOUT_SECONDS = 10
BLOCKED_POLL_INTERVAL_SECONDS = 0.05


def _record(family: TemplateFamily, branch: str, kind: str, fingerprint: str) -> RecordedFingerprint:
    return RecordedFingerprint(key=FingerprintKey(family=family, branch=branch, kind=kind), fingerprint=fingerprint)


async def _count_vertices(db: InfrahubDatabase) -> int:
    results = await db.execute_query(query="MATCH (f:TemplateFingerprint) RETURN count(f) AS total")
    return results[0]["total"]


async def _wait_for_blocked_transactions(db: InfrahubDatabase, count: int, unless_done: asyncio.Task[Any]) -> None:
    """Return once `count` transactions wait on a lock, or once `unless_done` has finished."""
    async with asyncio.timeout(BLOCKED_WAIT_TIMEOUT_SECONDS):
        while not unless_done.done():
            results = await db.execute_query(
                query="SHOW TRANSACTIONS YIELD status WHERE status STARTS WITH 'Blocked' RETURN count(*) AS blocked"
            )
            if results[0]["blocked"] >= count:
                return
            await asyncio.sleep(BLOCKED_POLL_INTERVAL_SECONDS)


async def test_get_by_family_returns_only_that_family(db: InfrahubDatabase, default_branch: Branch) -> None:
    repository = TemplateFingerprintRepository(db=db)
    await repository.upsert(
        [_record(LABEL, "main", "TestCar", "h1"), _record(HFID, "main", "TestCar", "h2")],
    )

    assert await repository.get_by_family(LABEL) == [_record(LABEL, "main", "TestCar", "h1")]
    assert await repository.get_by_family(HFID) == [_record(HFID, "main", "TestCar", "h2")]


async def test_upsert_creates_then_overwrites_one_vertex_per_key(db: InfrahubDatabase, default_branch: Branch) -> None:
    repository = TemplateFingerprintRepository(db=db)

    await repository.upsert([_record(LABEL, "main", "TestCar", "h1")])
    await repository.upsert([_record(LABEL, "main", "TestCar", "h2")])

    assert await repository.get_by_family(LABEL) == [_record(LABEL, "main", "TestCar", "h2")]
    assert await _count_vertices(db) == 1


async def test_writes_skip_branch_without_branch_vertex(db: InfrahubDatabase, default_branch: Branch) -> None:
    repository = TemplateFingerprintRepository(db=db)

    skipped = await repository.upsert([_record(LABEL, "deleted", "TestCar", "h1")])
    inserted = await repository.insert_missing([_record(LABEL, "deleted", "TestPerson", "h1")])

    assert skipped == ("deleted",)
    assert inserted == InsertMissingResult(created=0, skipped_branches=("deleted",))
    assert await _count_vertices(db) == 0


async def test_writes_skip_branch_being_deleted(db: InfrahubDatabase, default_branch: Branch) -> None:
    branch = await create_branch(branch_name="branch1", db=db)
    branch.status = BranchStatus.DELETING
    await branch.save(db=db)
    repository = TemplateFingerprintRepository(db=db)

    skipped = await repository.upsert([_record(LABEL, "branch1", "TestCar", "h1")])
    inserted = await repository.insert_missing([_record(LABEL, "branch1", "TestPerson", "h1")])

    assert skipped == ("branch1",)
    assert inserted == InsertMissingResult(created=0, skipped_branches=("branch1",))
    assert await _count_vertices(db) == 0


async def test_writes_to_a_branch_created_again_while_its_previous_deletion_is_unfinished(
    db: InfrahubDatabase, default_branch: Branch
) -> None:
    previous = await create_branch(branch_name="branch1", db=db)
    previous.status = BranchStatus.DELETING
    await previous.save(db=db)
    await create_branch(branch_name="branch1", db=db)
    repository = TemplateFingerprintRepository(db=db)

    skipped = await repository.upsert([_record(LABEL, "branch1", "TestCar", "h1")])
    inserted = await repository.insert_missing([_record(LABEL, "branch1", "TestPerson", "h2")])

    assert skipped == ()
    assert inserted == InsertMissingResult(created=1, skipped_branches=())
    assert await repository.get_by_family(LABEL) == [
        _record(LABEL, "branch1", "TestCar", "h1"),
        _record(LABEL, "branch1", "TestPerson", "h2"),
    ]


async def test_writes_skip_only_the_records_of_unwritable_branches(
    db: InfrahubDatabase, default_branch: Branch
) -> None:
    deleting = await create_branch(branch_name="deleting", db=db)
    deleting.status = BranchStatus.DELETING
    await deleting.save(db=db)
    repository = TemplateFingerprintRepository(db=db)

    skipped = await repository.upsert(
        [
            _record(LABEL, "main", "TestCar", "h1"),
            _record(LABEL, "missing", "TestCar", "h1"),
            _record(LABEL, "deleting", "TestCar", "h1"),
        ]
    )
    inserted = await repository.insert_missing(
        [
            _record(LABEL, "missing", "TestPerson", "h2"),
            _record(LABEL, "main", "TestPerson", "h2"),
            _record(LABEL, "deleting", "TestPerson", "h2"),
        ]
    )

    assert skipped == ("deleting", "missing")
    assert inserted == InsertMissingResult(created=1, skipped_branches=("deleting", "missing"))
    assert await repository.get_by_family(LABEL) == [
        _record(LABEL, "main", "TestCar", "h1"),
        _record(LABEL, "main", "TestPerson", "h2"),
    ]


async def test_writes_with_a_key_repeated_in_one_batch(db: InfrahubDatabase, default_branch: Branch) -> None:
    repository = TemplateFingerprintRepository(db=db)

    inserted = await repository.insert_missing(
        [_record(LABEL, "main", "TestCar", "h1"), _record(LABEL, "main", "TestCar", "h2")]
    )
    skipped = await repository.upsert([_record(HFID, "main", "TestCar", "h3"), _record(HFID, "main", "TestCar", "h4")])

    assert inserted == InsertMissingResult(created=1, skipped_branches=())
    assert skipped == ()
    assert await repository.get_by_family(LABEL) == [_record(LABEL, "main", "TestCar", "h2")]
    assert await repository.get_by_family(HFID) == [_record(HFID, "main", "TestCar", "h4")]
    assert await _count_vertices(db) == 2


async def test_write_waits_for_a_branch_deletion_that_has_started(db: InfrahubDatabase, default_branch: Branch) -> None:
    await create_branch(branch_name="branch1", db=db)

    async with db.start_session() as deleter_session, db.start_session() as writer_session:
        repository = TemplateFingerprintRepository(db=writer_session)
        async with deleter_session.start_transaction() as deleter:
            await deleter.execute_query(
                query="MATCH (b:Branch { name: $name }) SET b.status = $status",
                params={"name": "branch1", "status": BranchStatus.DELETING.value},
            )
            write = asyncio.create_task(repository.upsert([_record(LABEL, "branch1", "TestCar", "h1")]))
            await _wait_for_blocked_transactions(db, count=1, unless_done=write)
            write_blocked = not write.done()
        skipped = await write

    # The write holds no record yet: it waits on the branch lock until the new status commits.
    assert write_blocked
    assert skipped == ("branch1",)
    assert await _count_vertices(db) == 0


async def test_write_skips_a_branch_deleted_while_it_waited(db: InfrahubDatabase, default_branch: Branch) -> None:
    await create_branch(branch_name="branch1", db=db)

    async with db.start_session() as deleter_session, db.start_session() as writer_session:
        repository = TemplateFingerprintRepository(db=writer_session)
        async with deleter_session.start_transaction() as deleter:
            await deleter.execute_query(
                query="MATCH (b:Branch { name: $name }) DETACH DELETE b", params={"name": "branch1"}
            )
            write = asyncio.create_task(repository.upsert([_record(LABEL, "branch1", "TestCar", "h1")]))
            await _wait_for_blocked_transactions(db, count=1, unless_done=write)
            write_blocked = not write.done()
        skipped = await write

    # The write holds no record yet: it waits on the branch lock until the deletion commits.
    assert write_blocked
    assert skipped == ("branch1",)
    assert await _count_vertices(db) == 0


async def test_concurrent_writes_lock_branches_in_one_order(db: InfrahubDatabase, default_branch: Branch) -> None:
    await create_branch(branch_name="branch1", db=db)
    await create_branch(branch_name="branch2", db=db)

    async with db.start_session() as first_session, db.start_session() as second_session:
        results = await asyncio.gather(
            TemplateFingerprintRepository(db=first_session).upsert(
                [
                    _record(LABEL, "main", "TestCar", "h1"),
                    _record(LABEL, "branch1", "TestCar", "h1"),
                    _record(LABEL, "branch2", "TestCar", "h1"),
                ]
            ),
            TemplateFingerprintRepository(db=second_session).upsert(
                [
                    _record(HFID, "branch2", "TestCar", "h2"),
                    _record(HFID, "branch1", "TestCar", "h2"),
                    _record(HFID, "main", "TestCar", "h2"),
                ]
            ),
        )

    assert results == [(), ()]
    repository = TemplateFingerprintRepository(db=db)
    assert await repository.get_by_family(LABEL) == [
        _record(LABEL, "branch1", "TestCar", "h1"),
        _record(LABEL, "branch2", "TestCar", "h1"),
        _record(LABEL, "main", "TestCar", "h1"),
    ]
    assert await repository.get_by_family(HFID) == [
        _record(HFID, "branch1", "TestCar", "h2"),
        _record(HFID, "branch2", "TestCar", "h2"),
        _record(HFID, "main", "TestCar", "h2"),
    ]


async def test_write_locks_branches_in_name_order_whatever_the_input_order(
    db: InfrahubDatabase, default_branch: Branch
) -> None:
    await create_branch(branch_name="branch1", db=db)
    await create_branch(branch_name="branch2", db=db)
    lock_query = "MATCH (b:Branch { name: $name }) SET b._test_lock = TRUE REMOVE b._test_lock"

    async with (
        db.start_session() as holder_session,
        db.start_session() as writer_session,
        db.start_session() as probe_session,
    ):
        repository = TemplateFingerprintRepository(db=writer_session)
        async with holder_session.start_transaction() as holder:
            await holder.execute_query(query=lock_query, params={"name": "branch2"})
            write = asyncio.create_task(
                repository.upsert(
                    [_record(LABEL, "branch2", "TestCar", "h1"), _record(LABEL, "branch1", "TestCar", "h1")]
                )
            )
            await _wait_for_blocked_transactions(db, count=1, unless_done=write)
            write_blocked = not write.done()
            probe = asyncio.create_task(probe_session.execute_query(query=lock_query, params={"name": "branch1"}))
            await _wait_for_blocked_transactions(db, count=2, unless_done=probe)
            probe_blocked = not probe.done()
        skipped = await write
        await probe

    assert write_blocked
    # The probe waits only if the blocked write already holds branch1, so it locked branch1 before branch2.
    assert probe_blocked
    assert skipped == ()
    assert await TemplateFingerprintRepository(db=db).get_by_family(LABEL) == [
        _record(LABEL, "branch1", "TestCar", "h1"),
        _record(LABEL, "branch2", "TestCar", "h1"),
    ]


async def test_insert_missing_creates_only_missing_records(db: InfrahubDatabase, default_branch: Branch) -> None:
    await create_branch(branch_name="branch1", db=db)
    repository = TemplateFingerprintRepository(db=db)
    await repository.upsert([_record(LABEL, "main", "TestCar", "h-existing")])

    inserted = await repository.insert_missing(
        [
            _record(LABEL, "main", "TestCar", "h-new"),
            _record(LABEL, "main", "TestPerson", "h2"),
            _record(LABEL, "branch1", "TestCar", "h3"),
        ]
    )

    assert inserted == InsertMissingResult(created=2, skipped_branches=())
    assert await repository.get_by_family(LABEL) == [
        _record(LABEL, "branch1", "TestCar", "h3"),
        _record(LABEL, "main", "TestCar", "h-existing"),
        _record(LABEL, "main", "TestPerson", "h2"),
    ]
    assert await repository.insert_missing([_record(LABEL, "main", "TestPerson", "h-other")]) == InsertMissingResult(
        created=0, skipped_branches=()
    )


async def test_delete_removes_only_listed_keys(db: InfrahubDatabase, default_branch: Branch) -> None:
    repository = TemplateFingerprintRepository(db=db)
    await repository.upsert(
        [
            _record(LABEL, "main", "TestCar", "h1"),
            _record(LABEL, "main", "TestPerson", "h2"),
            _record(HFID, "main", "TestCar", "h3"),
        ]
    )

    await repository.delete([FingerprintKey(family=LABEL, branch="main", kind="TestCar")])

    assert await repository.get_by_family(LABEL) == [_record(LABEL, "main", "TestPerson", "h2")]
    assert await repository.get_by_family(HFID) == [_record(HFID, "main", "TestCar", "h3")]


async def test_delete_for_branch_removes_only_that_branch(db: InfrahubDatabase, default_branch: Branch) -> None:
    await create_branch(branch_name="branch1", db=db)
    repository = TemplateFingerprintRepository(db=db)
    await repository.upsert(
        [
            _record(LABEL, "branch1", "TestCar", "h1"),
            _record(HFID, "branch1", "TestCar", "h2"),
            _record(LABEL, "main", "TestCar", "h3"),
            _record(HFID, "main", "TestCar", "h4"),
        ]
    )

    await repository.delete_for_branch("branch1")

    assert await repository.get_by_family(LABEL) == [_record(LABEL, "main", "TestCar", "h3")]
    assert await repository.get_by_family(HFID) == [_record(HFID, "main", "TestCar", "h4")]


async def test_writes_on_empty_list_send_no_query(db: InfrahubDatabase, default_branch: Branch) -> None:
    counting_db = CountingInfrahubDatabase.from_db(db=db)
    repository = TemplateFingerprintRepository(db=counting_db)

    skipped = await repository.upsert([])
    inserted = await repository.insert_missing([])
    await repository.delete([])

    assert skipped == ()
    assert inserted == InsertMissingResult(created=0, skipped_branches=())
    assert sum(counting_db.query_counts.values()) == 0
