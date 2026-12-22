"""The command `infrahub recover apply`, from its preview to the line it prints for each branch."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import typer
from rich.console import Console

from infrahub.cli.recover import run_staged_apply_recovery
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot, internal_schema
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema_change.factory import build_staged_apply_recoverer
from infrahub.database.validation import verify_graph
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
    "The stopped apply on branch '{branch}' was not recovered. No worker holds the lock of the apply, so the apply may "
    "still run. Recover the apply with --force once no worker runs it."
)


def _console() -> Console:
    return Console(record=True, width=CONSOLE_WIDTH)


def _printed_lines(console: Console) -> list[str]:
    return [line.rstrip() for line in console.export_text().splitlines() if line.strip()]


class TestRecoverApplyCommand:
    """The cases run in order on the same database: nothing to recover, a refusal, a recovery, both at once, then a declined recovery."""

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
        apply = await seed_stopped_apply(db=db, cache=cache, branch_name="apply-without-a-lock", lock_holder=None)
        records = await read_schema_change_records(db=db)
        console = _console()

        # The command asks for no confirmation, because nothing can be recovered, and typer.Exit carries no message.
        with pytest.raises(typer.Exit, match=r"^$") as exit_info:
            await run_staged_apply_recovery(
                console=console,
                recoverer=self._recoverer(db=db, cache=cache),
                branch=apply.branch_name,
                yes=False,
                force=False,
            )

        assert exit_info.value.exit_code == 1
        assert _printed_lines(console) == [REFUSAL_WITHOUT_A_LOCK.format(branch="apply-without-a-lock")]
        assert await read_schema_change_records(db=db) == records

    async def test_recovery_prints_one_line_for_each_branch(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        apply = await seed_stopped_apply(
            db=db, cache=cache, branch_name="apply-of-a-stopped-worker", lock_holder=STOPPED_WORKER_ID
        )
        step_at = str((await read_schema_change_records(db=db))[apply.step_id].properties["at"])
        console = _console()

        await run_staged_apply_recovery(
            console=console,
            recoverer=self._recoverer(db=db, cache=cache),
            branch=apply.branch_name,
            yes=True,
            force=False,
        )

        assert _printed_lines(console) == [
            f"An apply of the schema change staged on branch 'apply-of-a-stopped-worker' stopped; its writes at "
            f"{step_at} will be rolled back.",
            "Recovered the stopped apply on branch 'apply-of-a-stopped-worker'. The schema change stays staged.",
        ]
        await verify_graph(db=db)
        assert (await read_schema_change_records(db=db))[apply.application_id].properties["status"] == "failed"

    async def test_recovery_of_every_branch_reports_a_refused_apply_once_and_recovers_the_other(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None
    ) -> None:
        """The apply without a lock of the refusal case before this one is still stopped, and is refused again."""
        recovered = await seed_stopped_apply(
            db=db, cache=cache, branch_name="recovered-apply", lock_holder=STOPPED_WORKER_ID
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
            f"An apply of the schema change staged on branch 'recovered-apply' stopped; its writes at {step_at} will "
            "be rolled back.",
            REFUSAL_WITHOUT_A_LOCK.format(branch="apply-without-a-lock"),
            "Recovered the stopped apply on branch 'recovered-apply'. The schema change stays staged.",
        ]
        await verify_graph(db=db)
        assert (await read_schema_change_records(db=db))[recovered.application_id].properties["status"] == "failed"

    async def test_declined_recovery_prints_the_refused_applies_and_changes_nothing(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The apply without a lock of the refusal case is still stopped, and is refused again."""
        declined = await seed_stopped_apply(
            db=db, cache=cache, branch_name="declined-apply", lock_holder=STOPPED_WORKER_ID
        )
        records = await read_schema_change_records(db=db)
        step_at = str(records[declined.step_id].properties["at"])
        monkeypatch.setattr(typer, "confirm", lambda *_args, **_kwargs: False)
        console = _console()

        # typer.Exit carries no message.
        with pytest.raises(typer.Exit, match=r"^$") as exit_info:
            await run_staged_apply_recovery(
                console=console, recoverer=self._recoverer(db=db, cache=cache), branch=None, yes=False, force=False
            )

        assert exit_info.value.exit_code == 1
        assert _printed_lines(console) == [
            f"An apply of the schema change staged on branch 'declined-apply' stopped; its writes at {step_at} will "
            "be rolled back.",
            REFUSAL_WITHOUT_A_LOCK.format(branch="apply-without-a-lock"),
            "Aborted; no changes were made.",
        ]
        assert (await read_schema_change_records(db=db))[declined.application_id].properties["status"] == "running"

    async def test_recovery_with_only_the_internal_schema_registered_recovers_the_apply(
        self, db: InfrahubDatabase, cache: MemoryCache, stored_schema: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The command registers only the internal schema, as here; the declined apply of the case before is recovered."""
        schema_manager = SchemaManager()
        schema_manager.register_schema(schema=SchemaRoot(**internal_schema))
        monkeypatch.setattr(registry, "schema", schema_manager)
        with pinned_apply_grace_period():
            recoverer = build_staged_apply_recoverer(
                db=db,
                schema_manager=schema_manager,
                cache=cache,
                worker_liveness=StaticWorkerLiveness(active_worker_ids=set()),
            )
        console = _console()

        await run_staged_apply_recovery(
            console=console, recoverer=recoverer, branch="declined-apply", yes=True, force=False
        )

        assert _printed_lines(console)[-1] == (
            "Recovered the stopped apply on branch 'declined-apply'. The schema change stays staged."
        )
        await verify_graph(db=db)
