from __future__ import annotations

import logging
import os
from contextlib import nullcontext
from typing import TYPE_CHECKING

import typer
from deepdiff import DeepDiff
from infrahub_sdk.async_typer import AsyncTyper
from prefect.client.orchestration import get_client

from infrahub import config
from infrahub.core.initialization import (
    create_anonymous_role,
    create_default_account_groups,
    get_root_node,
    initialize_registry,
)
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.shared import get_migration_console, suppress_internal_logs
from infrahub.core.protocols import CoreAccount, CoreObjectPermission
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.dependencies.registry import build_component_registry
from infrahub.exceptions import DatabaseError
from infrahub.license.reporting import license_report_lines
from infrahub.license.service import LicenseStatusReader, license_allows_start
from infrahub.lock import initialize_lock
from infrahub.log import get_logger
from infrahub.menu.menu import default_menu
from infrahub.menu.models import MenuDict
from infrahub.menu.repository import MenuRepository
from infrahub.menu.utils import create_default_menu
from infrahub.services.component import CommandHeartbeatWriter
from infrahub.services.heartbeat import FIRST_BEAT_TIMEOUT_SECONDS, WorkerHeartbeat, build_heartbeat_cache
from infrahub.trigger.tasks import trigger_configure_all
from infrahub.workers.dependencies import get_license_service
from infrahub.workflows.initialization import (
    setup_blocks,
    setup_deployments,
    setup_worker_pools,
)

from .constants import ERROR_BADGE, FAILED_BADGE, SUCCESS_BADGE
from .db import (
    CoreSchemaStatus,
    check_core_schema_diff,
    detect_migration_to_run,
    get_branches_needing_rebase,
    initialize_internal_schema,
    mark_branches_needing_rebase,
    migrate_database,
    trigger_rebase_branches,
    update_core_schema,
)
from .tasks import (
    TASK_HISTORY_REWRITE_COMMAND,
    UPGRADE_CLEANUP_MIN_OLD_RUNS,
    UPGRADE_CLEANUP_OPTION,
    TaskHistoryReading,
    clean_up_task_history_for_upgrade,
    read_task_history,
)

if TYPE_CHECKING:
    from infrahub.cli.context import CliContext
    from infrahub.core.branch.models import Branch
    from infrahub.core.schema_change.candidate import SchemaCandidateBuilder
    from infrahub.database import InfrahubDatabase
    from infrahub.license.service import LicenseService

app = AsyncTyper()
console = get_migration_console()


async def validate_prerequisites(db: InfrahubDatabase) -> bool:
    """Validate that the database is reachable and initialized before starting upgrade."""
    try:
        await get_root_node(db=db)
        return True
    except DatabaseError as exc:
        console.log(f"{ERROR_BADGE} Database prerequisite check failed: {exc}")
        return False
    # CLI prerequisite boundary: report any failure as an unreachable database and abort cleanly
    except Exception as exc:  # noqa: BLE001
        console.log(f"{ERROR_BADGE} Database is unreachable: {exc}")
        console.log(
            "  Verify that the database is running and that the connection settings in your configuration file are correct."
        )
        return False


def build_rebase_heartbeat() -> WorkerHeartbeat:
    """Build the heartbeat that tells a running worker that this command runs while it rebases the branches."""
    return WorkerHeartbeat(
        writer=CommandHeartbeatWriter(),
        cache_factory=build_heartbeat_cache,
        log=get_logger(),
        first_beat_timeout_seconds=FIRST_BEAT_TIMEOUT_SECONDS,
    )


@app.command(name="upgrade")
async def upgrade_cmd(
    ctx: typer.Context,
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
    check: bool = typer.Option(
        False,
        help=(
            "Report what the upgrade would do without writing anything to the database. "
            "Shows pending migrations and their types, whether the core schema needs an "
            "update, and which open branches need rebase."
        ),
    ),
    rebase_branches: bool = typer.Option(
        False,
        help=(
            "Automatically rebase every open branch that needs it after migrations run. "
            "Without this flag, the upgrade reports which branches need rebase and stops; "
            "rebase them manually later or re-run with this flag."
        ),
    ),
    interactive: bool = typer.Option(
        False,
        help=(
            "When combined with --rebase-branches, prompt y/N before rebasing each branch. "
            "Has no effect without --rebase-branches."
        ),
    ),
    no_task_history_cleanup: bool = typer.Option(
        False,
        UPGRADE_CLEANUP_OPTION,
        help=(
            "Do not clean up the task history during the upgrade. Without this option, when at least "
            f"{UPGRADE_CLEANUP_MIN_OLD_RUNS:,} finished task runs are older than the task history retention, the "
            "upgrade deletes them with their logs and artifacts, then rewrites each task history and activity log "
            f"table that is mostly free space. Run '{TASK_HISTORY_REWRITE_COMMAND}' later instead."
        ),
    ),
    verbose: bool = typer.Option(
        False,
        help=(
            "Also show internal infrahub and prefect logger output "
            "(schema-loader warnings, validator messages, workflow-client logs) "
            "from migrations and rebase that is suppressed by default. "
            "Per-step and per-migration progress messages are always shown "
            "and are not controlled by this flag."
        ),
    ),
) -> None:
    """Upgrade Infrahub to the latest version.

    Raises:
        typer.Exit: If the prerequisite validation, a database migration or the core schema update fails, or if the
            command cannot write its heartbeat before it rebases the branches.

    """
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)
    os.environ["PREFECT_SERVER_ANALYTICS_ENABLED"] = "false"

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)

    await initialize_registry(db=dbdriver)
    initialize_lock()

    build_component_registry()

    if not await validate_prerequisites(db=dbdriver):
        await dbdriver.close()
        raise typer.Exit(1)

    root_node = await get_root_node(db=dbdriver)
    license_service = get_license_service()

    if check:
        await _upgrade_check(
            db=dbdriver,
            root_node_graph_version=root_node.graph_version,
            candidate_builder=build_schema_candidate_builder(),
            license_service=license_service,
        )
        await dbdriver.close()
        return

    try:
        await _upgrade_execute(
            db=dbdriver,
            root_node_graph_version=root_node.graph_version,
            license_service=license_service,
            rebase_heartbeat=build_rebase_heartbeat(),
            rebase_branches=rebase_branches,
            interactive=interactive,
            verbose=verbose,
            skip_task_history_cleanup=no_task_history_cleanup,
        )
    finally:
        await dbdriver.close()


async def _upgrade_execute(
    db: InfrahubDatabase,
    root_node_graph_version: int,
    license_service: LicenseService,
    rebase_heartbeat: WorkerHeartbeat,
    rebase_branches: bool = False,
    interactive: bool = False,
    verbose: bool = False,
    skip_task_history_cleanup: bool = False,
) -> None:
    """Execute the full upgrade sequence with structured step output.

    Raises:
        typer.Exit: If a database migration or the core schema update fails, if the command cannot write its
            heartbeat before it rebases the branches, or if the rebase of a branch raises an unexpected error.

    """
    console.log("[bold]Step 1/7: Database migrations[/bold]")
    migrations = await detect_migration_to_run(current_graph_version=root_node_graph_version)

    with nullcontext() if verbose else suppress_internal_logs():
        if not await migrate_database(db=db, initialize=False, migrations=migrations, verbose=verbose):
            console.log(f"Upgrade cancelled due to migration failure. {FAILED_BADGE}")
            raise typer.Exit(1)

    console.log("[bold]Step 2/7: Internal schema[/bold]")
    await initialize_internal_schema()
    console.log("Internal schema initialized")

    console.log("[bold]Step 3/7: Core schema[/bold]")
    if verbose:
        await update_core_schema(db=db, candidate_builder=build_schema_candidate_builder(), initialize=False)
    else:
        with suppress_internal_logs():
            await update_core_schema(db=db, candidate_builder=build_schema_candidate_builder(), initialize=False)

    console.log("[bold]Step 4/7: Internal objects[/bold]")
    await upgrade_menu(db=db)
    await upgrade_permissions(db=db)

    console.log("[bold]Step 5/7: Task manager[/bold]")
    async with get_client(sync_client=False) as client:
        await setup_blocks()
        await setup_worker_pools(client=client)
        await setup_deployments(client=client)
        await trigger_configure_all()
        task_history = await read_task_history(client=client)
    console.log("Task manager configured")
    if task_history.line is not None:
        console.log(task_history.line)

    console.log("[bold]Step 6/7: Branch rebase[/bold]")
    branches = await mark_branches_needing_rebase(db=db)
    plural = len(branches) != 1
    console.log(
        f"Found {len(branches)} {'branches' if plural else 'branch'} that {'need' if plural else 'needs'} to be rebased"
    )

    if rebase_branches:
        branches_to_rebase: list[Branch] = []
        if not interactive:
            branches_to_rebase = branches
        else:
            for branch in branches:
                if typer.confirm(f"Rebase branch {branch.name}?"):
                    branches_to_rebase.append(branch)

        if verbose:
            await trigger_rebase_branches(db=db, branches=branches_to_rebase, heartbeat=rebase_heartbeat)
        else:
            with suppress_internal_logs():
                await trigger_rebase_branches(db=db, branches=branches_to_rebase, heartbeat=rebase_heartbeat)

    await _upgrade_task_history(reading=task_history, skip=skip_task_history_cleanup)

    console.log(f"[bold]Upgrade complete[/bold] {SUCCESS_BADGE}")
    await _print_license_section(service=license_service, db=db)


async def _upgrade_task_history(reading: TaskHistoryReading, skip: bool) -> None:
    """Run the last step, which cleans up a large task history backlog after the branches are rebased."""
    console.log("[bold]Step 7/7: Task history cleanup[/bold]")
    async with get_client(sync_client=False) as client:
        await clean_up_task_history_for_upgrade(client=client, reading=reading, skip=skip, console=console)


async def _upgrade_check(
    db: InfrahubDatabase,
    root_node_graph_version: int,
    candidate_builder: SchemaCandidateBuilder,
    license_service: LicenseService,
) -> None:
    """Display comprehensive upgrade status without executing any changes."""
    console.log("[bold]Infrahub Upgrade Check[/bold]")

    console.log("\nDatabase:")
    console.log("  Reachable: yes")

    console.log("\nDatabase migrations:")
    migrations = await detect_migration_to_run(current_graph_version=root_node_graph_version)
    if not migrations:
        console.log("  Up to date, nothing to do")

    await initialize_internal_schema()

    console.log("\nCore schema:")
    try:
        status = await check_core_schema_diff(db=db, candidate_builder=candidate_builder)
        match status:
            case CoreSchemaStatus.UPDATE_REQUIRED:
                console.log("  Schema has differences, update required")
            case CoreSchemaStatus.UP_TO_DATE:
                console.log("  Up to date, nothing to do")
            case CoreSchemaStatus.REFUSED:
                console.log("  The core schema update would stop with the error above")
    # Best-effort dry-run report: a failed schema probe is reported inline and the remaining checks still run
    except Exception as exc:  # noqa: BLE001
        console.log(f"  Unable to check: {exc}")

    console.log("\nBranches:")
    branches = await get_branches_needing_rebase(db=db)
    if branches:
        branch_names = ", ".join(b.name for b in branches)
        noun = "branches" if len(branches) != 1 else "branch"
        verb = "need" if len(branches) != 1 else "needs"
        console.log(f"  {len(branches)} {noun} {verb} rebase: {branch_names}")
    else:
        console.log("  No branches need rebase")

    await _print_license_section(service=license_service, db=db)
    console.log("\nRun 'infrahub upgrade' to apply all changes.")


async def _print_license_section(service: LicenseService, db: InfrahubDatabase) -> None:
    """Print whether the license agreement is accepted and the license state; never prompts or raises."""
    may_start = license_allows_start(service=service)
    status = await LicenseStatusReader(service=service).read(db=db) if may_start else None
    lines = license_report_lines(may_start=may_start, status=status)
    if lines:
        # The lines are plain text, and a square bracket in them must not be read as Rich markup.
        console.log("\n" + "\n".join(lines), markup=False)


async def upgrade_menu(db: InfrahubDatabase) -> None:
    menu_repository = MenuRepository(db=db)
    menu_nodes = await menu_repository.get_menu_db()
    menu_items = await menu_repository.get_menu(nodes=menu_nodes)
    default_menu_dict = MenuDict.from_definition_list(default_menu)

    if not menu_nodes:
        await create_default_menu(db=db)
        return

    diff_menu = DeepDiff(menu_items.to_rest(), default_menu_dict.to_rest(), ignore_order=True)

    if not diff_menu:
        console.log("Menu up to date, nothing to update")
        return

    await menu_repository.update_menu(existing_menu=menu_items, new_menu=default_menu_dict, menu_nodes=menu_nodes)
    console.log("Menu has been updated")


async def upgrade_permissions(db: InfrahubDatabase) -> None:
    existing_permissions = await NodeManager.query(schema=CoreObjectPermission, db=db, limit=1)
    if existing_permissions:
        console.log("Permissions up to date, nothing to update")
        return

    await setup_permissions(db=db)
    console.log("Permissions have been updated")


async def setup_permissions(db: InfrahubDatabase) -> None:
    existing_accounts = await NodeManager.query(schema=CoreAccount, db=db, limit=1)
    await create_default_account_groups(db=db, admin_accounts=existing_accounts)

    if config.SETTINGS.main.allow_anonymous_access:
        await create_anonymous_role(db=db)
