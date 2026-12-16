"""The command `infrahub recover apply`, from its preview to the line it prints for each branch."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import typer
from rich.console import Console

from infrahub.cli.recover import build_command_staged_apply_recoverer, run_staged_apply_recovery
from infrahub.core.registry import registry
from infrahub.core.schema_change.factory import build_staged_apply_recoverer
from infrahub.lock import InfrahubLockRegistry
from tests.adapters.cache import MemoryCache
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.component.core.schema_change.helpers import pinned_apply_grace_period
from tests.component.core.schema_change.staging.helpers import STOPPED_WORKER_ID, seed_stopped_apply
from tests.helpers.schema_change import read_schema_change_records
from tests.helpers.schema_load import store_default_branch_schema

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.staging.apply_recoverer import StagedApplyRecoverer
    from infrahub.database import InfrahubDatabase

CONSOLE_WIDTH = 400
REFUSAL_WITHOUT_A_LOCK = (
    "The apply on branch '{branch}' was not recovered. No worker holds the lock of the apply, so the apply may "
    "still run. Check in the task list that the task 'Apply the staged schema change' of the branch is COMPLETED, "
    "FAILED, CANCELLED or CRASHED, then recover the apply with --force."
)
ROLLBACK_PREVIEW = (
    "An apply of the schema change staged on branch '{branch}' did not end; its writes at {at} will be rolled back "
    "and the branch reopened."
)
RECOVERED = "Recovered the apply on branch '{branch}'. The branch is open again, and the schema change stays staged."


def _console() -> Console:
    return Console(record=True, width=CONSOLE_WIDTH)


def _printed_lines(console: Console) -> list[str]:
    return [line.rstrip() for line in console.export_text().splitlines() if line.strip()]


class TestRecoverApplyCommand:
    """The cases run in order on the same database, each one on the branches that the cases before it left.

    Nothing to recover, a refusal, a recovery, both at once, then a declined confirmation and a recovery through the
    recoverer of the command, each of one branch.
    """

    @pytest.fixture(scope="class")
    async def cache(self) -> MemoryCache:
        return MemoryCache()

    @pytest.fixture(scope="class")
    async def stored_schema(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> None:
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)

    def _recoverer(self, db: InfrahubDatabase, cache: MemoryCache) -> StagedApplyRecoverer:
        with pinned_apply_grace_period():
            return build_staged_apply_recoverer(
                db=db,
                schema_manager=registry.schema,
                cache=cache,
                lock_registry=InfrahubLockRegistry(local_only=True),
                worker_liveness=StaticWorkerLiveness(active_worker_ids=set()),
            )

    async def test_nothing_to_recover_is_reported(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        console = _console()

        await run_staged_apply_recovery(
            console=console, recoverer=self._recoverer(db=db, cache=cache), branch=None, yes=True, force=False
        )

        assert _printed_lines(console) == ["No stopped apply to recover."]

    async def test_refused_recovery_prints_the_refusal_and_exits_with_an_error(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "apply-without-a-lock"
        await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=None)
        records = await read_schema_change_records(db=db)
        console = _console()

        # The command asks for no confirmation, because nothing can be recovered, and typer.Exit carries no message.
        with pytest.raises(typer.Exit, match=r"^$") as exit_info:
            await run_staged_apply_recovery(
                console=console,
                recoverer=self._recoverer(db=db, cache=cache),
                branch=branch_name,
                yes=False,
                force=False,
            )

        assert exit_info.value.exit_code == 1
        assert _printed_lines(console) == [REFUSAL_WITHOUT_A_LOCK.format(branch="apply-without-a-lock")]
        assert await read_schema_change_records(db=db) == records

    async def test_recovery_prints_one_line_for_each_branch(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        branch_name = "apply-of-a-stopped-worker"
        apply = await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=STOPPED_WORKER_ID)
        step_at = str((await read_schema_change_records(db=db))[apply.step_id].properties["at"])
        console = _console()

        await run_staged_apply_recovery(
            console=console,
            recoverer=self._recoverer(db=db, cache=cache),
            branch=branch_name,
            yes=True,
            force=False,
        )

        assert _printed_lines(console) == [
            ROLLBACK_PREVIEW.format(branch="apply-of-a-stopped-worker", at=step_at),
            RECOVERED.format(branch="apply-of-a-stopped-worker"),
        ]

    async def test_recovery_of_every_branch_reports_a_refused_apply_once_and_recovers_the_other(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        """The apply without a lock of the refusal case before this one is still stopped, and is refused again."""
        recovered_branch_name = "recovered-apply"
        recovered = await seed_stopped_apply(
            db=db, cache=cache, branch_name=recovered_branch_name, lock_holder=STOPPED_WORKER_ID
        )
        records = await read_schema_change_records(db=db)
        step_at = str(records[recovered.step_id].properties["at"])
        console = _console()

        # typer.Exit carries no message.
        with pytest.raises(typer.Exit, match=r"^$") as exit_info:
            await run_staged_apply_recovery(
                console=console, recoverer=self._recoverer(db=db, cache=cache), branch=None, yes=True, force=False
            )

        assert exit_info.value.exit_code == 1
        assert _printed_lines(console) == [
            ROLLBACK_PREVIEW.format(branch="recovered-apply", at=step_at),
            REFUSAL_WITHOUT_A_LOCK.format(branch="apply-without-a-lock"),
            RECOVERED.format(branch="recovered-apply"),
        ]

    async def test_declined_confirmation_changes_nothing_and_exits_with_an_error(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        branch_name = "apply-whose-recovery-is-declined"
        apply = await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=STOPPED_WORKER_ID)
        records = await read_schema_change_records(db=db)
        step_at = str(records[apply.step_id].properties["at"])
        monkeypatch.setattr(typer, "confirm", lambda _text: False)
        console = _console()

        # typer.Exit carries no message.
        with pytest.raises(typer.Exit, match=r"^$") as exit_info:
            await run_staged_apply_recovery(
                console=console,
                recoverer=self._recoverer(db=db, cache=cache),
                branch=branch_name,
                yes=False,
                force=False,
            )

        assert exit_info.value.exit_code == 1
        assert _printed_lines(console) == [
            ROLLBACK_PREVIEW.format(branch="apply-whose-recovery-is-declined", at=step_at),
            "Aborted; no changes were made.",
        ]
        assert await read_schema_change_records(db=db) == records

    async def test_recoverer_of_the_command_recovers_the_apply(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The recoverer replaces the schema of the registry, which the test puts back."""
        monkeypatch.setattr(registry, "schema", registry.schema)
        branch_name = "apply-recovered-by-the-command"
        apply = await seed_stopped_apply(db=db, cache=cache, branch_name=branch_name, lock_holder=STOPPED_WORKER_ID)
        step_at = str((await read_schema_change_records(db=db))[apply.step_id].properties["at"])
        with pinned_apply_grace_period():
            recoverer = build_command_staged_apply_recoverer(
                db=db, cache=cache, worker_liveness=StaticWorkerLiveness(active_worker_ids=set())
            )
        console = _console()

        await run_staged_apply_recovery(console=console, recoverer=recoverer, branch=branch_name, yes=True, force=False)

        assert _printed_lines(console) == [
            ROLLBACK_PREVIEW.format(branch="apply-recovered-by-the-command", at=step_at),
            RECOVERED.format(branch="apply-recovered-by-the-command"),
        ]
