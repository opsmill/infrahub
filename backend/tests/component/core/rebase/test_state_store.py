from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.initialization import create_branch
from infrahub.core.merge.rollback_handler import PreMergeState
from infrahub.core.models import SchemaBranchHash
from infrahub.core.rebase.rollback_parts import RebaseStateRestorer
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.registry import registry
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import BranchNotFoundError, ValidationError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from infrahub.database import InfrahubDatabase

USER_ID = "17a41f28-3bbd-4b6d-9b55-6f0c5d2a8e11"
REBASE_STARTED_AT = Timestamp().add(days=1).to_string()
"""A start time later than the `branched_from` of each branch that a test creates, which a start requires."""

LATER_REBASE_STARTED_AT = Timestamp().add(days=1, minutes=15).to_string()
SCHEMA_HASH_AFTER_THE_REBASE = SchemaBranchHash(
    main="5f2c0d7e9a1b4c3d8e6f7a0b1c2d3e4f",
    nodes={"TestDevice": "0a1b2c3d4e5f60718293a4b5c6d7e8f9"},
    generics={"TestEndpoint": "9f8e7d6c5b4a39281706f5e4d3c2b1a0"},
)
DESCRIPTION_OF_THE_OTHER_WRITER = "Serial numbers of the devices of the Denver site"


async def create_branch_with_status(*, db: InfrahubDatabase, name: str, status: BranchStatus) -> Branch:
    """Create a branch that the database and the registry hold with the status given."""
    branch = await create_branch(branch_name=name, db=db)
    branch.status = status
    await branch.save(db=db)
    return branch


@pytest.fixture
def state_store(db: InfrahubDatabase) -> RebaseBranchStateStore:
    return RebaseBranchStateStore(db=db, branch_registry=registry)


@dataclass(frozen=True)
class RestoredStatusCase:
    name: str
    branch_name: str
    status_before: BranchStatus


RESTORED_STATUS_CASES = [
    RestoredStatusCase(name="open", branch_name="restored-to-open", status_before=BranchStatus.OPEN),
    RestoredStatusCase(
        name="need_rebase", branch_name="restored-to-need-rebase", status_before=BranchStatus.NEED_REBASE
    ),
    RestoredStatusCase(
        name="need_upgrade_rebase",
        branch_name="restored-to-need-upgrade-rebase",
        status_before=BranchStatus.NEED_UPGRADE_REBASE,
    ),
]


@dataclass(frozen=True)
class OpenUnlessUpgradeNeededCase:
    name: str
    branch_name: str
    status_before_rebase: BranchStatus
    expected_status: BranchStatus


OPEN_UNLESS_UPGRADE_NEEDED_CASES = [
    OpenUnlessUpgradeNeededCase(
        name="need_rebase",
        branch_name="opened-after-need-rebase",
        status_before_rebase=BranchStatus.NEED_REBASE,
        expected_status=BranchStatus.OPEN,
    ),
    OpenUnlessUpgradeNeededCase(
        name="need_upgrade_rebase",
        branch_name="kept-for-an-upgrade-rebase",
        status_before_rebase=BranchStatus.NEED_UPGRADE_REBASE,
        expected_status=BranchStatus.NEED_UPGRADE_REBASE,
    ),
]


@dataclass(frozen=True)
class WriteAfterTheEndCase:
    name: str
    branch_name: str
    write: Callable[[RebaseBranchStateStore, Branch], Awaitable[None]]


WRITE_AFTER_THE_END_CASES = [
    WriteAfterTheEndCase(
        name="open",
        branch_name="opened-after-another-start",
        write=lambda state_store, branch: state_store.open(
            branch=branch, schema_hash=SCHEMA_HASH_AFTER_THE_REBASE, user_id=USER_ID
        ),
    ),
    WriteAfterTheEndCase(
        name="restore",
        branch_name="restored-after-another-start",
        write=lambda state_store, branch: state_store.restore(branch=branch, user_id=USER_ID),
    ),
]


@pytest.mark.usefixtures("default_branch_scope_class")
class TestStateOfARebaseInOneDatabase:
    """The tests share one database that holds no schema, and each test writes the state of a branch of its own."""

    async def test_refresh_gives_a_branch_object_read_earlier_each_value_that_the_database_holds(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        branch_name = "read-before-two-rebases"
        branch = await create_branch(branch_name=branch_name, db=db)
        branch_read_earlier = await Branch.get_by_name(name=branch_name, db=db)
        await state_store.start(branch=branch, at=Timestamp(REBASE_STARTED_AT))
        await state_store.open(branch=branch, schema_hash=SCHEMA_HASH_AFTER_THE_REBASE, user_id=USER_ID)
        branch.branched_from = REBASE_STARTED_AT
        await branch.save(db=db)
        await state_store.start(branch=branch, at=Timestamp(LATER_REBASE_STARTED_AT))
        assert branch_read_earlier.status == BranchStatus.OPEN
        assert branch_read_earlier.rebase_started_at is None

        await state_store.refresh(branch=branch_read_earlier)

        stored = await Branch.get_by_name(name=branch_name, db=db)
        assert branch_read_earlier.model_dump() == stored.model_dump()
        assert branch_read_earlier.status == BranchStatus.NEED_REBASE
        assert branch_read_earlier.status_before_rebase == BranchStatus.OPEN
        assert branch_read_earlier.rebase_started_at == LATER_REBASE_STARTED_AT
        assert branch_read_earlier.branched_from == REBASE_STARTED_AT
        assert branch_read_earlier.schema_hash == SCHEMA_HASH_AFTER_THE_REBASE
        assert branch_read_earlier.updated_by == SYSTEM_USER_ID

    async def test_refresh_raises_for_a_branch_that_the_database_does_not_hold(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        branch = Branch(name="never-created")

        with pytest.raises(BranchNotFoundError, match=r"^Branch: never-created not found\.$"):
            await state_store.refresh(branch=branch)

    async def test_start_stores_the_status_from_before_then_sets_need_rebase_and_the_start_time(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        branch_name = "started"
        branch = await create_branch_with_status(db=db, name=branch_name, status=BranchStatus.NEED_UPGRADE_REBASE)

        await state_store.start(branch=branch, at=Timestamp(REBASE_STARTED_AT))

        stored = await Branch.get_by_name(name=branch_name, db=db)
        assert stored.status == BranchStatus.NEED_REBASE
        assert stored.rebase_started_at == REBASE_STARTED_AT
        assert stored.status_before_rebase == BranchStatus.NEED_UPGRADE_REBASE
        cached = registry.branch[branch_name]
        assert cached is not branch
        assert cached.status == BranchStatus.NEED_REBASE
        assert cached.rebase_started_at == REBASE_STARTED_AT
        assert cached.status_before_rebase == BranchStatus.NEED_UPGRADE_REBASE

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in RESTORED_STATUS_CASES])
    async def test_restore_sets_the_status_from_before_and_clears_both_properties(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore, case: RestoredStatusCase
    ) -> None:
        branch = await create_branch_with_status(db=db, name=case.branch_name, status=case.status_before)
        await state_store.start(branch=branch, at=Timestamp(REBASE_STARTED_AT))

        await state_store.restore(branch=branch, user_id=USER_ID)

        stored = await Branch.get_by_name(name=case.branch_name, db=db)
        assert stored.status == case.status_before
        assert stored.rebase_started_at is None
        assert stored.status_before_rebase is None
        assert stored.updated_by == USER_ID
        cached = registry.branch[case.branch_name]
        assert cached is not branch
        assert cached.status == case.status_before
        assert cached.rebase_started_at is None
        assert cached.status_before_rebase is None

    async def test_restore_replaces_a_branched_from_that_the_rebase_set_on_the_branch_object(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        branch_name = "restored-with-branched-from"
        branch = await create_branch(branch_name=branch_name, db=db)
        branched_from_before = (await Branch.get_by_name(name=branch_name, db=db)).branched_from
        assert branched_from_before is not None
        rebase_at = Timestamp()
        assert rebase_at > Timestamp(branched_from_before)
        pre_state = PreMergeState(
            captured_at=rebase_at,
            target_schema_changed_at=branch.schema_changed_at,
            source_branched_from=branched_from_before,
        )
        await state_store.start(branch=branch, at=rebase_at)
        branch.branched_from = rebase_at.to_string()

        await RebaseStateRestorer(state_store=state_store, branch=branch).restore(pre_state=pre_state, user_id=USER_ID)

        stored = await Branch.get_by_name(name=branch_name, db=db)
        assert stored.branched_from == branched_from_before
        assert stored.status == BranchStatus.OPEN
        assert stored.rebase_started_at is None
        assert stored.status_before_rebase is None
        assert stored.updated_by == USER_ID
        assert branch.branched_from == branched_from_before
        cached = registry.branch[branch_name]
        assert cached is not branch
        assert cached.branched_from == branched_from_before
        assert cached.status == BranchStatus.OPEN

    async def test_open_sets_open_and_the_schema_hash_and_clears_both_properties(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        branch_name = "opened"
        branch = await create_branch_with_status(db=db, name=branch_name, status=BranchStatus.NEED_UPGRADE_REBASE)
        await state_store.start(branch=branch, at=Timestamp(REBASE_STARTED_AT))
        state_store.cache_branch_object(branch=branch)

        await state_store.open(branch=branch, schema_hash=SCHEMA_HASH_AFTER_THE_REBASE, user_id=USER_ID)

        stored = await Branch.get_by_name(name=branch_name, db=db)
        assert stored.status == BranchStatus.OPEN
        assert stored.schema_hash == SCHEMA_HASH_AFTER_THE_REBASE
        assert stored.rebase_started_at is None
        assert stored.status_before_rebase is None
        assert stored.updated_by == USER_ID
        cached = registry.branch[branch_name]
        assert cached is not branch
        assert cached.status == BranchStatus.OPEN
        assert cached.schema_hash == SCHEMA_HASH_AFTER_THE_REBASE
        assert cached.rebase_started_at is None
        assert cached.status_before_rebase is None

    async def test_open_leaves_the_cached_branch_of_a_worker_that_has_not_loaded_the_stored_schema(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        """A refresh of the branches loads a schema only when the cached hash differs from the stored hash."""
        branch_name = "opened-by-a-worker-with-an-older-schema"
        branch = await create_branch(branch_name=branch_name, db=db)
        await state_store.start(branch=branch, at=Timestamp(REBASE_STARTED_AT))
        cached = registry.branch[branch_name]
        cached_hash = cached.schema_hash
        assert cached_hash is not None
        assert cached_hash.main != SCHEMA_HASH_AFTER_THE_REBASE.main

        await state_store.open(branch=branch, schema_hash=SCHEMA_HASH_AFTER_THE_REBASE, user_id=USER_ID)

        assert (await Branch.get_by_name(name=branch_name, db=db)).schema_hash == SCHEMA_HASH_AFTER_THE_REBASE
        assert registry.branch[branch_name] is cached
        assert cached.schema_hash == cached_hash

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in WRITE_AFTER_THE_END_CASES])
    async def test_write_that_ends_a_rebase_changes_nothing_once_another_rebase_of_the_branch_started(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore, case: WriteAfterTheEndCase
    ) -> None:
        branch = await create_branch_with_status(db=db, name=case.branch_name, status=BranchStatus.OPEN)
        await state_store.start(branch=branch, at=Timestamp(REBASE_STARTED_AT))
        branch_of_the_other_worker = await Branch.get_by_name(name=case.branch_name, db=db)
        await state_store.restore(branch=branch_of_the_other_worker, user_id=SYSTEM_USER_ID)
        await state_store.start(branch=branch_of_the_other_worker, at=Timestamp(LATER_REBASE_STARTED_AT))
        stored_before = await Branch.get_by_name(name=case.branch_name, db=db)

        with pytest.raises(
            ValueError,
            match=(
                rf"^Branch '{case.branch_name}' no longer holds the start time of the rebase that this write ends: "
                rf"{re.escape(REBASE_STARTED_AT)}$"
            ),
        ):
            await case.write(state_store, branch)

        stored = await Branch.get_by_name(name=case.branch_name, db=db)
        assert stored.model_dump() == stored_before.model_dump()
        assert registry.branch[case.branch_name].rebase_started_at == LATER_REBASE_STARTED_AT

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in OPEN_UNLESS_UPGRADE_NEEDED_CASES])
    async def test_open_unless_upgrade_needed_keeps_only_the_status_that_an_upgrade_gave_the_branch(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore, case: OpenUnlessUpgradeNeededCase
    ) -> None:
        branch = await create_branch_with_status(db=db, name=case.branch_name, status=case.status_before_rebase)
        await state_store.start(branch=branch, at=Timestamp(REBASE_STARTED_AT))
        state_store.cache_branch_object(branch=branch)

        await state_store.open_unless_upgrade_needed(
            branch=branch, schema_hash=SCHEMA_HASH_AFTER_THE_REBASE, user_id=USER_ID
        )

        stored = await Branch.get_by_name(name=case.branch_name, db=db)
        assert stored.status == case.expected_status
        assert stored.schema_hash == SCHEMA_HASH_AFTER_THE_REBASE
        assert stored.rebase_started_at is None
        assert stored.status_before_rebase is None
        assert stored.updated_by == USER_ID
        cached = registry.branch[case.branch_name]
        assert cached is not branch
        assert cached.status == case.expected_status
        assert cached.schema_hash == SCHEMA_HASH_AFTER_THE_REBASE
        assert cached.rebase_started_at is None
        assert cached.status_before_rebase is None

    async def test_status_set_outside_a_rebase_is_the_status_of_a_branch_that_holds_no_start_time(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        branch_name = "marked-outside-a-rebase"
        branch = await create_branch_with_status(db=db, name=branch_name, status=BranchStatus.OPEN)

        await state_store.set_status_outside_rebase(branch=branch, status=BranchStatus.NEED_UPGRADE_REBASE)

        stored = await Branch.get_by_name(name=branch_name, db=db)
        assert stored.status == BranchStatus.NEED_UPGRADE_REBASE
        assert stored.rebase_started_at is None
        assert stored.status_before_rebase is None

    async def test_status_set_outside_a_rebase_is_the_status_that_a_restore_gives_a_branch_whose_rebase_has_not_ended(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        branch_name = "marked-during-a-rebase"
        branch = await create_branch_with_status(db=db, name=branch_name, status=BranchStatus.OPEN)
        await state_store.start(branch=branch, at=Timestamp(REBASE_STARTED_AT))
        branch_of_the_other_writer = await Branch.get_by_name(name=branch_name, db=db)

        await state_store.set_status_outside_rebase(
            branch=branch_of_the_other_writer, status=BranchStatus.NEED_UPGRADE_REBASE
        )

        during_the_rebase = await Branch.get_by_name(name=branch_name, db=db)
        assert during_the_rebase.status == BranchStatus.NEED_REBASE
        assert during_the_rebase.rebase_started_at == REBASE_STARTED_AT
        assert during_the_rebase.status_before_rebase == BranchStatus.NEED_UPGRADE_REBASE

        await state_store.restore(branch=during_the_rebase, user_id=USER_ID)

        stored = await Branch.get_by_name(name=branch_name, db=db)
        assert stored.status == BranchStatus.NEED_UPGRADE_REBASE
        assert stored.rebase_started_at is None
        assert stored.status_before_rebase is None

    async def test_restore_gives_the_status_from_before_that_another_writer_stored_after_the_branch_object_was_read(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        branch_name = "marked-after-the-read"
        branch = await create_branch_with_status(db=db, name=branch_name, status=BranchStatus.OPEN)
        await state_store.start(branch=branch, at=Timestamp())
        branch_of_the_other_writer = await Branch.get_by_name(name=branch_name, db=db)
        await state_store.set_status_outside_rebase(
            branch=branch_of_the_other_writer, status=BranchStatus.NEED_UPGRADE_REBASE
        )
        assert branch.status_before_rebase == BranchStatus.OPEN

        await state_store.restore(branch=branch, user_id=USER_ID)

        stored = await Branch.get_by_name(name=branch_name, db=db)
        assert stored.status == BranchStatus.NEED_UPGRADE_REBASE
        assert stored.rebase_started_at is None
        assert stored.status_before_rebase is None
        assert (branch.status, branch.rebase_started_at, branch.status_before_rebase) == (
            BranchStatus.NEED_UPGRADE_REBASE,
            None,
            None,
        )
        assert registry.branch[branch_name].status == BranchStatus.NEED_UPGRADE_REBASE

    async def test_save_of_a_branch_object_read_before_a_rebase_started_keeps_the_status_and_the_properties_of_the_rebase(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        branch_name = "saved-during-a-rebase"
        branch = await create_branch(branch_name=branch_name, db=db)
        branch_of_the_other_writer = await Branch.get_by_name(name=branch_name, db=db)
        started_at = Timestamp()
        await state_store.start(branch=branch, at=started_at)
        assert branch_of_the_other_writer.status == BranchStatus.OPEN
        branch_of_the_other_writer.description = DESCRIPTION_OF_THE_OTHER_WRITER

        await branch_of_the_other_writer.save(db=db, user_id=USER_ID)

        stored = await Branch.get_by_name(name=branch_name, db=db)
        assert stored.status == BranchStatus.NEED_REBASE
        assert stored.rebase_started_at == started_at.to_string()
        assert stored.status_before_rebase == BranchStatus.OPEN
        assert stored.description == DESCRIPTION_OF_THE_OTHER_WRITER
        assert stored.updated_by == USER_ID
        assert (
            branch_of_the_other_writer.status,
            branch_of_the_other_writer.rebase_started_at,
            branch_of_the_other_writer.status_before_rebase,
        ) == (BranchStatus.NEED_REBASE, started_at.to_string(), BranchStatus.OPEN)

    async def test_open_keeps_a_description_that_another_writer_saved_during_the_rebase(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        branch_name = "described-during-a-rebase"
        branch = await create_branch(branch_name=branch_name, db=db)
        await state_store.start(branch=branch, at=Timestamp())
        branch_of_the_other_writer = await Branch.get_by_name(name=branch_name, db=db)
        branch_of_the_other_writer.description = DESCRIPTION_OF_THE_OTHER_WRITER
        await branch_of_the_other_writer.save(db=db)

        await state_store.open(branch=branch, schema_hash=SCHEMA_HASH_AFTER_THE_REBASE, user_id=USER_ID)

        stored = await Branch.get_by_name(name=branch_name, db=db)
        assert stored.description == DESCRIPTION_OF_THE_OTHER_WRITER
        assert stored.status == BranchStatus.OPEN
        assert stored.schema_hash == SCHEMA_HASH_AFTER_THE_REBASE
        assert stored.rebase_started_at is None
        assert stored.status_before_rebase is None
        assert stored.updated_by == USER_ID

    async def test_start_at_a_time_that_is_not_later_than_branched_from_is_refused_and_changes_nothing(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        branch_name = "started-too-early"
        branch = await create_branch_with_status(db=db, name=branch_name, status=BranchStatus.NEED_UPGRADE_REBASE)
        stored_before = await Branch.get_by_name(name=branch_name, db=db)
        branched_from = Timestamp(stored_before.get_branched_from())

        for not_later_than_branched_from in (branched_from.subtract(seconds=1), branched_from):
            with pytest.raises(
                ValidationError,
                match=(
                    rf"^The rebase of branch '{branch_name}' cannot start, because the clock of this worker is behind "
                    r"the time at which the branch was created or last rebased\. The branch is unchanged\. Rebase the "
                    r"branch again\.$"
                ),
            ):
                await state_store.start(branch=branch, at=not_later_than_branched_from)

            stored = await Branch.get_by_name(name=branch_name, db=db)
            assert stored.model_dump() == stored_before.model_dump()
            assert (branch.status, branch.rebase_started_at, branch.status_before_rebase) == (
                BranchStatus.NEED_UPGRADE_REBASE,
                None,
                None,
            )
            cached = registry.branch[branch_name]
            assert (cached.status, cached.rebase_started_at) == (BranchStatus.NEED_UPGRADE_REBASE, None)

    async def test_start_of_a_branch_that_holds_a_start_time_raises_and_changes_nothing(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        branch_name = "started-twice"
        branch = await create_branch_with_status(db=db, name=branch_name, status=BranchStatus.NEED_UPGRADE_REBASE)
        await state_store.start(branch=branch, at=Timestamp(REBASE_STARTED_AT))

        with pytest.raises(
            ValueError,
            match=rf"^Branch '{branch_name}' already holds the start time of a rebase: {re.escape(REBASE_STARTED_AT)}$",
        ):
            await state_store.start(branch=branch, at=Timestamp(LATER_REBASE_STARTED_AT))

        stored = await Branch.get_by_name(name=branch_name, db=db)
        assert stored.status == BranchStatus.NEED_REBASE
        assert stored.rebase_started_at == REBASE_STARTED_AT
        assert stored.status_before_rebase == BranchStatus.NEED_UPGRADE_REBASE
        cached = registry.branch[branch_name]
        assert cached.status == BranchStatus.NEED_REBASE
        assert cached.rebase_started_at == REBASE_STARTED_AT
        assert cached.status_before_rebase == BranchStatus.NEED_UPGRADE_REBASE

    async def test_start_of_a_branch_that_is_being_merged_is_refused_and_changes_nothing(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        branch_name = "started-during-a-merge"
        branch_read_before_the_merge = await create_branch(branch_name=branch_name, db=db)
        merged_branch = await Branch.get_by_name(name=branch_name, db=db)
        merged_branch.status = BranchStatus.MERGING
        await merged_branch.save(db=db)

        with pytest.raises(
            ValidationError,
            match=(
                rf"^The rebase of branch '{branch_name}' cannot start, because the status of the branch is MERGING\. "
                r"The branch is unchanged\.$"
            ),
        ):
            await state_store.start(branch=branch_read_before_the_merge, at=Timestamp(REBASE_STARTED_AT))

        stored = await Branch.get_by_name(name=branch_name, db=db)
        assert stored.model_dump() == merged_branch.model_dump()

    async def test_restore_of_a_branch_with_no_status_from_before_raises_and_changes_nothing(
        self, db: InfrahubDatabase, state_store: RebaseBranchStateStore
    ) -> None:
        branch_name = "restored-without-a-rebase"
        branch = await create_branch_with_status(db=db, name=branch_name, status=BranchStatus.NEED_REBASE)

        with pytest.raises(ValueError, match=rf"^Branch '{branch_name}' holds no status from before a rebase$"):
            await state_store.restore(branch=branch, user_id=USER_ID)

        stored = await Branch.get_by_name(name=branch_name, db=db)
        assert stored.status == BranchStatus.NEED_REBASE
        assert stored.rebase_started_at is None
        assert stored.status_before_rebase is None
        assert stored.updated_by == SYSTEM_USER_ID
        assert registry.branch[branch_name].status == BranchStatus.NEED_REBASE


async def test_list_started_returns_the_branches_that_hold_a_start_time_and_are_not_in_deletion_in_the_order_of_their_names(
    db: InfrahubDatabase, default_branch: Branch, state_store: RebaseBranchStateStore
) -> None:
    site_codes = await create_branch_with_status(db=db, name="site-codes", status=BranchStatus.NEED_UPGRADE_REBASE)
    await state_store.start(branch=site_codes, at=Timestamp(LATER_REBASE_STARTED_AT))
    circuit_ids = await create_branch_with_status(db=db, name="circuit-ids", status=BranchStatus.OPEN)
    await state_store.start(branch=circuit_ids, at=Timestamp(REBASE_STARTED_AT))
    await create_branch_with_status(db=db, name="never-rebased", status=BranchStatus.NEED_REBASE)
    restored = await create_branch_with_status(db=db, name="rebase-restored", status=BranchStatus.OPEN)
    await state_store.start(branch=restored, at=Timestamp(REBASE_STARTED_AT))
    await state_store.restore(branch=restored, user_id=USER_ID)
    opened = await create_branch_with_status(db=db, name="rebase-ended", status=BranchStatus.NEED_REBASE)
    await state_store.start(branch=opened, at=Timestamp(REBASE_STARTED_AT))
    await state_store.open(branch=opened, schema_hash=SCHEMA_HASH_AFTER_THE_REBASE, user_id=USER_ID)
    in_deletion = await create_branch_with_status(db=db, name="deletion-started", status=BranchStatus.OPEN)
    await state_store.start(branch=in_deletion, at=Timestamp(REBASE_STARTED_AT))
    # A save does not write the status of a branch that holds a start time, so the test writes the status itself.
    await db.execute_query(
        query="""
        MATCH (n:Branch {name: $name})
        SET n.status = $status
        """,
        params={"name": "deletion-started", "status": BranchStatus.DELETING.value},
        name="test_set_the_status_of_a_branch_that_holds_a_start_time",
    )
    await create_branch_with_status(db=db, name="stored-without-the-properties", status=BranchStatus.OPEN)
    await db.execute_query(
        query="""
        MATCH (n:Branch {name: $name})
        REMOVE n.rebase_started_at, n.status_before_rebase
        """,
        params={"name": "stored-without-the-properties"},
        name="test_remove_the_rebase_properties_of_a_branch",
    )

    started = await state_store.list_started()

    assert [(started_rebase.name, started_rebase.rebase_started_at) for started_rebase in started] == [
        ("circuit-ids", Timestamp(REBASE_STARTED_AT)),
        ("site-codes", Timestamp(LATER_REBASE_STARTED_AT)),
    ]
