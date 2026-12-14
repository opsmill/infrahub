"""The command `infrahub recover apply`, from its preview to the line it prints for each branch."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import typer
from rich.console import Console

from infrahub.cli.recover import run_staged_apply_recovery
from infrahub.core.registry import registry
from infrahub.core.schema_change.factory import build_staged_apply_recoverer
from tests.adapters.cache import MemoryCache
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.component.core.schema_change.staging.helpers import (
    STOPPED_WORKER_ID,
    apply_grace_period,
    seed_stopped_apply,
)
from tests.helpers.schema_change import read_schema_change_records
from tests.helpers.schema_load import store_default_branch_schema

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.staging.apply_recoverer import StagedApplyRecoverer
    from infrahub.database import InfrahubDatabase

GRACE_PERIOD_SECONDS = 60
"""Shorter than the age of a seeded apply."""

CONSOLE_WIDTH = 400


def _console() -> Console:
    return Console(record=True, width=CONSOLE_WIDTH)


def _printed_lines(console: Console) -> list[str]:
    return [line.rstrip() for line in console.export_text().splitlines() if line.strip()]


class TestRecoverApplyCommand:
    """The cases run in order on the same database: nothing to recover, a refusal, then a recovery."""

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

    @staticmethod
    def _recoverer(db: InfrahubDatabase, cache: MemoryCache) -> StagedApplyRecoverer:
        with apply_grace_period(seconds=GRACE_PERIOD_SECONDS):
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

        with pytest.raises(typer.Exit) as exit_info:
            await run_staged_apply_recovery(
                console=console,
                recoverer=self._recoverer(db=db, cache=cache),
                branch=apply.branch_name,
                yes=False,
                force=False,
            )

        refusal = (
            "The stopped apply on branch 'apply-without-a-lock' was not recovered: No worker holds the lock of the "
            "apply, so the apply may still run. Recover the apply with --force once no worker runs it."
        )
        assert exit_info.value.exit_code == 1
        assert _printed_lines(console) == [refusal, refusal]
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
        assert (await read_schema_change_records(db=db))[apply.application_id].properties["status"] == "failed"
