from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import typer
from infrahub_sdk.async_typer import AsyncTyper
from rich.console import Console

from infrahub import config
from infrahub.components import ComponentType
from infrahub.core.branch import Branch
from infrahub.core.diff.diff_locker import DiffLocker
from infrahub.core.initialization import initialize_registry
from infrahub.core.merge.application_closer import MergeApplicationCloser
from infrahub.core.merge.failure_identifier import MergeFailureIdentifier
from infrahub.core.merge.failure_recoverer import MergeFailureRecoverer, RecoveryOutcome, RecoveryReport
from infrahub.core.merge.schema_realigner import DestinationSchemaRealigner
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema_change.factory import build_merge_application_repository, build_staged_apply_recoverer
from infrahub.core.schema_change.staging.apply_recoverer import (
    StagedApplyRecoverer,
    StagedApplyRecoveryOutcome,
    StagedApplyRecoveryReport,
)
from infrahub.dependencies.registry import build_component_registry
from infrahub.locks.cleaner import StaleLockCleaner
from infrahub.workers.dependencies import get_cache, get_component, set_component_type

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.cli.context import CliContext

app = AsyncTyper()


# The callback registers this Typer app as a command group so that subcommands (e.g. ``merge``) nest
# under ``recover`` and it carries the group help. A single-subcommand group would otherwise collapse
# to the subcommand itself, losing the ``recover`` grouping.
@app.callback()
def callback() -> None:
    """Recover from failed operations."""


def _print_report(console: Console, report: RecoveryReport) -> None:
    if report.outcome is RecoveryOutcome.NOTHING_TO_RECOVER:
        console.print("[green]No failed merge to recover.[/green]")
    elif report.outcome is RecoveryOutcome.ORPHANED_CLEARED:
        console.print("[yellow]Cleared a stale merge-protection marker; there was no branch to recover.[/yellow]")
    elif report.outcome is RecoveryOutcome.RECOVERED:
        console.print(f"[bold green]Recovered the failed merge on branch '{report.branch}'.[/bold green]")
        if report.proposed_change is not None:
            console.print(f"Proposed change '{report.proposed_change}' was reset to OPEN.")
        console.print("Writes to the default branch are allowed again.")
    elif report.outcome is RecoveryOutcome.FAILED:
        console.print(
            f"[red]Recovery of branch '{report.branch}' failed. The branch stays protected; "
            f"review the logs and retry.[/red]"
        )


@app.command(name="merge")
async def recover_cmd(
    ctx: typer.Context,
    branch: str | None = typer.Argument(
        None, help="Name of the branch to recover; if omitted, the failed merge is auto-detected."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt."),
    force: bool = typer.Option(
        False,
        "--force",
        "-f",
        help="Recover even when the merge lock is absent/ambiguous, not just when the worker is confirmed dead.",
    ),
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """Recover a failed branch merge.

    Roll back the partial graph merge and reset the branch (and any associated proposed change) to
    OPEN, then lift the write protection so the default branch is writable again. Idempotent: a run
    with nothing to recover reports so and makes no changes. By default only a merge whose worker is
    confirmed dead is recovered; pass --force to also recover a merge stuck with an absent/ambiguous
    lock.

    Raises:
        Exit: When the recovery does not complete successfully (raises typer.Exit to signal a
            non-zero exit status to the caller).

    """
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)

    console = Console()

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    db = await context.init_db(retry=1)

    try:
        await initialize_registry(db=db)
        set_component_type(component_type=ComponentType.API_SERVER)
        build_component_registry()

        cache = await get_cache()
        component = await get_component()
        merge_applications = build_merge_application_repository(db=db)
        application_closer = MergeApplicationCloser(merge_applications=merge_applications)
        merge_write_blocker = MergeWriteBlocker(cache=cache)
        default_branch = await Branch.get_by_name(db=db, name=registry.default_branch)

        # The proposed-change lookup during recovery resolves its schema through ``db.schema``, which
        # prefers a schema attached to the db over the global registry. Build the internal and core
        # schema in a fresh, registry-independent manager and attach it to the db, so recovery works
        # without depending on (or mutating) the global registry or any user-defined schema.
        schema_manager = SchemaManager()
        schema_branch = schema_manager.register_schema(schema=SchemaRoot(**internal_schema), branch=default_branch.name)
        schema_branch.load_schema(schema=SchemaRoot(**core_models))
        schema_branch.process()
        db.add_schema(schema=schema_branch, name=default_branch.name)

        identifier = MergeFailureIdentifier(
            db=db,
            cache=cache,
            component=component,
            merge_write_blocker=merge_write_blocker,
            default_branch=default_branch,
            grace_period_seconds=config.SETTINGS.main.merge_failure_grace_period_seconds,
            merge_applications=merge_applications,
            application_closer=application_closer,
        )
        recoverer = MergeFailureRecoverer(
            db=db,
            merge_write_blocker=merge_write_blocker,
            identifier=identifier,
            default_branch=default_branch,
            cache=cache,
            rollbacker=GraphRollbacker(db=db),
            schema_realigner=DestinationSchemaRealigner(
                db=db, schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=schema_manager)
            ),
            lock_cleaner=StaleLockCleaner(cache=cache, worker_liveness=component),
            diff_locker=DiffLocker(),
            merge_applications=merge_applications,
            application_closer=application_closer,
        )

        preview = await recoverer.preview(force=force, branch_name=branch)
        if preview.outcome is RecoveryOutcome.RECOVERABLE:
            console.print(f"A failed merge was found on branch [bold]'{preview.branch}'[/bold].")
            if preview.merge_started_at is not None:
                console.print(f"The merge started at {preview.merge_started_at}.")
            if preview.proposed_change is not None:
                console.print(f"Associated proposed change: {preview.proposed_change}.")

            if not yes and not typer.confirm("Recover this failed merge?"):
                console.print("Aborted; no changes were made.")
                raise typer.Exit(code=1)

        # Pin recovery to the branch that was previewed and confirmed
        report = await recoverer.recover(force=force, branch_name=branch or preview.branch)
        _print_report(console=console, report=report)
        if report.outcome is RecoveryOutcome.FAILED:
            raise typer.Exit(code=1)
    finally:
        await db.close()


def _print_apply_reports(console: Console, reports: Sequence[StagedApplyRecoveryReport]) -> None:
    for report in sorted(reports, key=lambda report: (report.branch, report.application_id)):
        _print_apply_report(console=console, report=report)


def _print_apply_report(console: Console, report: StagedApplyRecoveryReport) -> None:
    match report.outcome:
        case StagedApplyRecoveryOutcome.RECOVERABLE:
            console.print(
                f"An apply of the schema change staged on branch [bold]'{report.branch}'[/bold] stopped; "
                f"its writes at {report.at.to_string()} will be rolled back."
            )
        case StagedApplyRecoveryOutcome.RECOVERED:
            console.print(
                f"[bold green]Recovered the stopped apply on branch '{report.branch}'. "
                "The schema change stays staged.[/bold green]"
            )
        case StagedApplyRecoveryOutcome.REFUSED:
            console.print(f"[red]The stopped apply on branch '{report.branch}' was not recovered. {report.error}[/red]")
        case StagedApplyRecoveryOutcome.FAILED:
            console.print(
                f"[red]Recovery of the stopped apply on branch '{report.branch}' failed. {report.error}[/red]"
            )


async def run_staged_apply_recovery(
    *, console: Console, recoverer: StagedApplyRecoverer, branch: str | None, yes: bool, force: bool
) -> None:
    """Print the stopped applies to recover, ask for confirmation unless `yes`, recover them, and print one line for each.

    The recovery is pinned to the applies that the preview listed as recoverable, which the operator confirmed. An apply
    whose recovery the preview refuses is reported once, with its refusal.

    Raises:
        Exit: When the confirmation is declined, or a recovery is refused or fails, to give a non-zero exit status.

    """
    preview = await recoverer.preview(branch_name=branch, force=force)
    if not preview:
        console.print("[green]No stopped apply to recover.[/green]")
        return
    recoverable_ids = frozenset(
        report.application_id for report in preview if report.outcome is StagedApplyRecoveryOutcome.RECOVERABLE
    )
    for report in preview:
        if report.application_id in recoverable_ids:
            _print_apply_report(console=console, report=report)

    reports = [report for report in preview if report.application_id not in recoverable_ids]
    if recoverable_ids:
        if not yes and not typer.confirm("Recover these stopped applies?"):
            _print_apply_reports(console=console, reports=reports)
            console.print("Aborted; no changes were made.")
            raise typer.Exit(code=1)
        reports += await recoverer.recover(branch_name=branch, application_ids=recoverable_ids, force=force)
    if not reports:
        console.print("[green]No stopped apply to recover.[/green]")
        return

    _print_apply_reports(console=console, reports=reports)
    if any(report.outcome is not StagedApplyRecoveryOutcome.RECOVERED for report in reports):
        raise typer.Exit(code=1)


@app.command(name="apply")
async def recover_apply_cmd(
    ctx: typer.Context,
    branch: str | None = typer.Argument(
        None, help="Name of the branch whose stopped apply to recover; if omitted, the stopped applies of every branch."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt."),
    force: bool = typer.Option(
        False,
        "--force",
        "-f",
        help="Recover even when no worker holds the lock of the apply, or a migration of the apply is waiting or running.",
    ),
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """Recover the apply of a staged schema change whose worker stopped.

    Roll back the writes of the apply on its branch, restore the schema hash of the branch, and set the apply to
    failed; the schema change stays staged. A run with nothing to recover reports so and makes no changes. By default
    only an apply whose lock is held by a worker that is no longer active is recovered, and not while a migration of
    the apply is waiting or running; pass --force to recover it anyway.

    Raises:
        Exit: When a recovery is refused or does not complete successfully (raises typer.Exit to signal a non-zero
            exit status to the caller).

    """
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)

    console = Console()

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    db = await context.init_db(retry=1)

    try:
        await initialize_registry(db=db)
        set_component_type(component_type=ComponentType.API_SERVER)
        build_component_registry()

        cache = await get_cache()
        component = await get_component()

        # The realignment reads the stored schema of any branch, and the reads of a branch other than the default one
        # find the internal schema through the registry.
        schema_manager = SchemaManager()
        schema_manager.register_schema(schema=SchemaRoot(**internal_schema))
        registry.schema = schema_manager

        recoverer = build_staged_apply_recoverer(
            db=db, schema_manager=schema_manager, cache=cache, worker_liveness=component
        )
        await run_staged_apply_recovery(console=console, recoverer=recoverer, branch=branch, yes=yes, force=force)
    finally:
        await db.close()
