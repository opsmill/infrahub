from __future__ import annotations

import contextlib
import inspect
import logging
import os
import time
from collections import defaultdict
from csv import DictReader, DictWriter
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

import typer
import ujson
from infrahub_sdk.async_typer import AsyncTyper
from prefect.testing.utilities import prefect_test_harness
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from infrahub import config
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.tasks import rebase_branch_during_upgrade
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.diff.diff_locker import DiffLocker
from infrahub.core.diff.parent_node_adder import DiffParentNodeAdder
from infrahub.core.diff.repository.deserializer import EnrichedDiffDeserializer
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.diff.unfrozen_deleter import UnfrozenDiffDeleter, UnfrozenDiffDeletionPlanner
from infrahub.core.graph import GRAPH_VERSION
from infrahub.core.graph.constraints import ConstraintManagerBase, ConstraintManagerMemgraph, ConstraintManagerNeo4j
from infrahub.core.graph.index import node_indexes, rel_indexes
from infrahub.core.graph.schema import (
    GRAPH_SCHEMA,
    GraphAttributeProperties,
    GraphLineageSetProperties,
    GraphNodeProperties,
    GraphRelationshipDefault,
    GraphRelationshipIsPartOf,
    GraphRelationshipProperties,
)
from infrahub.core.initialization import get_root_node, initialize_registry, reset_deployment_id
from infrahub.core.merge.merge_locker import MergeLocker
from infrahub.core.migrations.exceptions import MigrationFailureError
from infrahub.core.migrations.graph import MIGRATIONS, get_graph_migrations, get_migration_by_number
from infrahub.core.migrations.shared import (
    BaseMigration,
    GraphMigration,
    MigrationInput,
    get_migration_console,
    suppress_internal_logs,
)
from infrahub.core.rebase.errors import RebaseEndedByAnotherWorkerError
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.cleared_fields import SchemaFieldClears
from infrahub.core.schema.definitions.deprecated import deprecated_models
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.update_coordinator import DirectMigrations, SchemaUpdateCoordinator
from infrahub.core.schema_change.application_runner import error_text
from infrahub.core.schema_change.enums import SchemaChangeSource
from infrahub.core.schema_change.factory import (
    build_schema_candidate_builder,
    build_schema_change_application_runner,
    build_schema_change_repository,
)
from infrahub.core.timestamp import Timestamp
from infrahub.core.utils import count_nodes, delete_all_nodes
from infrahub.core.validators.models.validate_migration import SchemaValidateMigrationData
from infrahub.core.validators.tasks import schema_validate_migrations
from infrahub.database import DatabaseType
from infrahub.database.memgraph import IndexManagerMemgraph
from infrahub.database.neo4j import IndexManagerNeo4j
from infrahub.dependencies.registry import build_component_registry
from infrahub.exceptions import RebaseNotEndedError, ValidationError
from infrahub.lock import initialize_lock

from .constants import APPLIED_BADGE, ERROR_BADGE, FAILED_BADGE, SUCCESS_BADGE
from .db_commands.account_group_tree_report import account_group_tree_report
from .db_commands.check_inheritance import check_inheritance
from .db_commands.clean_duplicate_schema_fields import clean_duplicate_schema_fields
from .db_commands.ownership_report import ownership_report
from .db_commands.reset import (
    get_configured_task_manager_database_url,
    get_task_manager_database_dialect,
    is_graph_database_configured,
    mask_connection_url_password,
    reset_task_manager_database,
    task_manager_database,
)
from .patch import patch_app


def get_timestamp_string() -> str:
    """Generate a timestamp string in the format YYYYMMDD-HHMMSS."""
    return datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")


if TYPE_CHECKING:
    from collections.abc import Sequence

    from prefect.server.database.interface import PrefectDBInterface

    from infrahub.cli.context import CliContext
    from infrahub.core.root import Root
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate, SchemaCandidateBuilder
    from infrahub.database import InfrahubDatabase
    from infrahub.database.index import IndexManagerBase
    from infrahub.services.heartbeat import WorkerHeartbeat


app = AsyncTyper()
app.add_typer(patch_app, name="patch")

PERMISSIONS_AVAILABLE = ["read", "write", "admin"]


class ConstraintAction(StrEnum):
    SHOW = "show"
    ADD = "add"
    DROP = "drop"


class CoreSchemaStatus(StrEnum):
    UP_TO_DATE = "up_to_date"
    UPDATE_REQUIRED = "update_required"
    REFUSED = "refused"


class IndexAction(StrEnum):
    SHOW = "show"
    ADD = "add"
    DROP = "drop"


def _get_migration_type_name(migration: BaseMigration) -> str:
    """Return the base migration type name (e.g. 'GraphMigration') instead of the concrete class name."""
    for base in type(migration).__mro__:
        if base is not BaseMigration and BaseMigration in base.__bases__:
            return base.__name__
    return type(migration).__name__


def _get_migration_display_name(migration: BaseMigration) -> str:
    """Return the migration name without the numeric prefix (e.g. 'add_version_to_graph' from '001_add_version_to_graph')."""
    parts = migration.name.split("_", 1)
    return parts[1] if len(parts) > 1 and parts[0].isdigit() else migration.name


@app.callback()
def callback() -> None:
    """Manage the graph in the database."""


async def do_migrate(
    db: InfrahubDatabase,
    root_node: Root,
    check: bool = False,
    migration_number: int | None = None,
    verbose: bool = False,
) -> bool:
    """Core migration logic that can be called independently of CLI.

    Args:
        db: The database connection.
        root_node: The root node containing the current graph version.
        check: If True, only check which migrations need to run without applying them.
        migration_number: If provided, run only this specific migration.
        verbose: If True, leave the internal infrahub/prefect loggers unsuppressed.
            Per-migration progress is printed either way.

    Returns:
        False if a migration failed, True otherwise, including when no migration ran.

    """
    migrations = await detect_migration_to_run(
        current_graph_version=root_node.graph_version, migration_number=migration_number
    )

    if check or not migrations:
        return True

    if verbose:
        return await migrate_database(
            db=db,
            migrations=migrations,
            initialize=True,
            update_graph_version=(migration_number is None),
            verbose=verbose,
        )
    with suppress_internal_logs():
        return await migrate_database(
            db=db,
            migrations=migrations,
            initialize=True,
            update_graph_version=(migration_number is None),
            verbose=verbose,
        )


@app.command(name="migrate")
async def migrate_cmd(
    ctx: typer.Context,
    check: bool = typer.Option(False, help="Check the state of the database without applying the migrations."),
    plan: bool = typer.Option(False, help="Show the migration plan without executing."),
    verbose: bool = typer.Option(
        False,
        help=(
            "Also show internal infrahub and prefect logger output "
            "(schema-loader warnings, validator messages, workflow-client logs) "
            "that is suppressed by default. Per-migration progress messages are "
            "always shown and are not controlled by this flag."
        ),
    ),
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
    migration_number: int | None = typer.Option(
        None, help="Apply a specific migration by number, regardless of current database version"
    ),
) -> None:
    """Check the current format of the internal graph and apply the necessary migrations.

    Raises:
        typer.Exit: If a migration fails.

    """
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)

    root_node = await get_root_node(db=dbdriver)

    if plan or check:
        migrations = await detect_migration_to_run(
            current_graph_version=root_node.graph_version, migration_number=migration_number
        )
        if plan and migrations:
            display_migration_plan(migrations)
        await dbdriver.close()
        return

    try:
        migrated = await do_migrate(
            db=dbdriver, root_node=root_node, check=False, migration_number=migration_number, verbose=verbose
        )
    finally:
        await dbdriver.close()

    if not migrated:
        raise typer.Exit(1)


def display_migration_plan(migrations: Sequence[BaseMigration]) -> None:
    """Display a migration execution plan without running anything."""
    console = get_migration_console()
    console.log(f"Migration plan ({len(migrations)} pending):")
    for idx, migration in enumerate(migrations, 1):
        migration_type = _get_migration_type_name(migration)
        console.log(f"  {idx}. {_get_migration_display_name(migration):<50s} {migration_type}")
        if isinstance(migration, GraphMigration) and migration.queries:
            query_names = ", ".join(q.__name__ for q in migration.queries)
            console.log(f"         Queries: {query_names}")
    console.log("No migrations were applied. Run 'infrahub db migrate' to apply.")


@app.command(name="showmigrations")
async def showmigrations_cmd(
    ctx: typer.Context,
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """Display all migrations and their applied/pending status."""
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)

    root_node = await get_root_node(db=dbdriver)
    graph_version = root_node.graph_version

    console = Console()
    console.print(f"\nMigration list (database version: {graph_version}, target version: {GRAPH_VERSION}):\n")

    for migration_class in MIGRATIONS:
        migration = migration_class.init()
        num = migration.number
        migration_type = _get_migration_type_name(migration)
        applied = graph_version >= num
        status = "[green]\\[X][/green]" if applied else "[ ]"
        display_name = _get_migration_display_name(migration)
        console.print(f" {status} {num:03d}  {display_name:<50s} {migration_type}")

    await dbdriver.close()


@app.command(name="showmigration")
async def showmigration_cmd(
    ctx: typer.Context,
    migration_number: int = typer.Argument(..., help="Migration number to inspect"),
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """Show detailed information about a specific migration.

    Raises:
        typer.Exit: If the migration number does not match any known migration.

    """
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)

    try:
        migration = get_migration_by_number(migration_number)
    except ValueError as exc:
        get_migration_console().log(f"{ERROR_BADGE} {exc}")
        await dbdriver.close()
        raise typer.Exit(1) from exc

    root_node = await get_root_node(db=dbdriver)
    graph_version = root_node.graph_version
    applied = graph_version >= migration_number
    status = "Applied" if applied else "Pending"
    migration_type = _get_migration_type_name(migration)

    console = Console()
    console.print(f"\nMigration {migration_number:03d}: {_get_migration_display_name(migration)}")
    console.print(f"  Type:            {migration_type}")
    console.print(f"  Minimum version: {migration.minimum_version}")
    console.print(f"  Status:          {status}")

    with contextlib.suppress(TypeError, OSError):
        source_file = inspect.getfile(type(migration))
        console.print(f"  Source:          {source_file}")

    if migration.description:
        console.print(f"  Description:     {migration.description}")

    if isinstance(migration, GraphMigration) and migration.queries:
        console.print("\n  Queries:")
        for idx, query_class in enumerate(migration.queries, 1):
            query_type = getattr(query_class, "type", None)
            type_label = f" ({query_type.name})" if query_type else ""
            console.print(f"    {idx}. {query_class.__name__}{type_label}")

    await dbdriver.close()


@app.command(name="check-inheritance")
async def check_inheritance_cmd(
    ctx: typer.Context,
    fix: bool = typer.Option(False, help="Fix the inheritance of any invalid nodes."),
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """Check the database for any vertices with incorrect inheritance.

    Raises:
        Exit: When inheritance checks fail (raises typer.Exit to terminate the CLI command).

    """
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)
    await initialize_registry(db=dbdriver)

    success = await check_inheritance(db=dbdriver, fix=fix)
    if not success:
        raise typer.Exit(code=1)

    await dbdriver.close()


@app.command(name="reset-deployment-id")
async def reset_deployment_id_cmd(
    ctx: typer.Context,
    deployment_id: str | None = typer.Option(
        None, "--deployment-id", help="Set an explicit UUID instead of generating a random one."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt."),
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """Reset the internal deployment_id on the Root node.

    Running Infrahub server and worker processes cache this value at startup and
    must be restarted after this command to pick up the new value.

    Raises:
        Exit: When the provided deployment_id is not a valid UUID, the user declines the
            confirmation prompt, or resetting the deployment_id fails (raises typer.Exit to
            terminate the CLI command).

    """
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)

    console = Console()

    if deployment_id is not None:
        try:
            UUID(deployment_id)
        except ValueError:
            console.print(f"[red]{deployment_id!r} is not a valid UUID.[/red]")
            raise typer.Exit(code=1) from None

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)

    try:
        root = await get_root_node(db=dbdriver)
        current = str(root.get_uuid())
        console.print(f"Current deployment_id: [bold]{current}[/bold]")

        if not yes and not typer.confirm("Reset the deployment_id?"):
            console.print("Aborted.")
            raise typer.Exit(code=1)

        try:
            old_uuid, new_uuid = await reset_deployment_id(db=dbdriver, new_uuid=deployment_id)
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=1) from exc

        console.print(f"New deployment_id:     [bold green]{new_uuid}[/bold green]")
        console.print(f"(was {old_uuid})")
        console.print(
            "[yellow]Restart all running Infrahub server and worker processes to pick up the new value.[/yellow]"
        )
    finally:
        await dbdriver.close()


@app.command(name="reset")
async def reset_cmd(
    ctx: typer.Context,
    yes_graph: bool = typer.Option(
        False, "--yes-graph", help="Reset the graph database without asking for confirmation."
    ),
    yes_task_manager: bool = typer.Option(
        False, "--yes-task-manager", help="Reset the task manager database without asking for confirmation."
    ),
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """Erase all Infrahub data from the databases configured in this environment.

    This resets Infrahub completely: objects, schemas, branches, accounts, permissions, task history
    and logs are permanently erased and cannot be recovered, so make sure a backup exists before
    running it. The graph database is reset when its connection is configured, through INFRAHUB_DB_* settings
    or the `database` section of the configuration file: every vertex and edge is removed, indexes
    and constraints are kept. The task manager (Prefect) database is reset when
    PREFECT_API_DATABASE_CONNECTION_URL is set: every table is dropped and recreated empty. A
    database that is not configured is skipped, and each configured one is confirmed separately
    unless its --yes flag is given. Each Infrahub container only knows its own database, so run the
    command in the infrahub-server container to reset the graph and in the task-manager container
    to reset the task manager. Stop the Infrahub server and task workers first and start them
    again afterwards: on startup the server initializes the empty databases exactly as on a first
    installation.

    Raises:
        Exit: When no database is configured, the task manager database URL is unsupported or its
            database unreachable, or every configured database is declined at its confirmation
            prompt (raises typer.Exit to terminate the CLI command).

    """
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)
    logging.getLogger("alembic").setLevel(logging.WARNING)

    console = Console()

    config.load_and_exit(config_file_name=config_file)

    graph_configured = is_graph_database_configured(database_settings=config.SETTINGS.database)
    task_manager_db_url = get_configured_task_manager_database_url()

    if not graph_configured and task_manager_db_url is None:
        console.print(
            "[red]No database is configured in this environment: neither an INFRAHUB_DB_* setting "
            "nor PREFECT_API_DATABASE_CONNECTION_URL is set.[/red]"
        )
        raise typer.Exit(code=1)

    if task_manager_db_url is not None:
        try:
            get_task_manager_database_dialect(connection_url=task_manager_db_url)
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=1) from exc

    dbdriver: InfrahubDatabase | None = None
    if graph_configured:
        context: CliContext = ctx.obj
        dbdriver = await context.init_db(retry=1)

    try:
        with contextlib.ExitStack() as stack:
            vertex_count = 0
            if dbdriver is not None:
                database_settings = config.SETTINGS.database
                graph_target = (
                    f"{database_settings.db_type.value} at {database_settings.address}:{database_settings.port}"
                )
                if database_settings.database:
                    graph_target += f", database {database_settings.database}"
                vertex_count = await count_nodes(db=dbdriver)
                console.print(f"Graph database:        [bold]{graph_target}[/bold] ({vertex_count} vertices)")
            else:
                console.print(
                    "Graph database:        [yellow]not configured here (no INFRAHUB_DB_* setting), skipped[/yellow]"
                )

            task_db: PrefectDBInterface | None = None
            if task_manager_db_url is not None:
                task_db = stack.enter_context(task_manager_database(connection_url=task_manager_db_url))
                masked_url = mask_connection_url_password(connection_url=task_manager_db_url)
                if not await task_db.is_db_connectable():
                    console.print(f"[red]Cannot connect to the task manager database at {masked_url}.[/red]")
                    raise typer.Exit(code=1)
                console.print(f"Task manager database: [bold]{masked_url}[/bold]")
            else:
                console.print(
                    "Task manager database: [yellow]not configured here "
                    "(PREFECT_API_DATABASE_CONNECTION_URL is unset), skipped[/yellow]"
                )

            console.print(
                "[bold red]WARNING: this resets Infrahub completely. All data in the databases listed above "
                "is permanently erased and cannot be recovered. Make sure you have a backup before "
                "continuing.[/bold red]"
            )

            # Collect every decision before the first wipe, so a declined prompt never follows a
            # deletion that already happened.
            reset_graph = False
            if dbdriver is not None:
                reset_graph = yes_graph or typer.confirm(
                    "Erase ALL Infrahub data from the graph database (objects, schemas, branches, accounts, "
                    "permissions)? This cannot be undone."
                )
                if not reset_graph:
                    console.print("[yellow]Graph database: skipped.[/yellow]")
            reset_task_manager = False
            if task_db is not None:
                reset_task_manager = yes_task_manager or typer.confirm(
                    "Erase ALL task manager data (task history, logs, schedules)? This cannot be undone."
                )
                if not reset_task_manager:
                    console.print("[yellow]Task manager database: skipped.[/yellow]")

            if dbdriver is not None and reset_graph:
                await delete_all_nodes(db=dbdriver)
                console.print(f"[green]Graph database reset: {vertex_count} vertices deleted.[/green]")

            if task_db is not None and reset_task_manager:
                await reset_task_manager_database(task_db=task_db)
                console.print("[green]Task manager database reset: all tables dropped and recreated.[/green]")

        if not reset_graph and not reset_task_manager:
            console.print("[yellow]Nothing was reset.[/yellow]")
            raise typer.Exit(code=1)
        console.print(
            "[yellow]Start the Infrahub server and task workers again to initialize the empty databases.[/yellow]"
        )
    finally:
        if dbdriver is not None:
            await dbdriver.close()


@app.command(name="delete-diffs")
async def delete_diffs_cmd(
    ctx: typer.Context,
    branch: str | None = typer.Option(
        None,
        "--branch",
        "-b",
        help="Only delete the diffs of this branch, which does not need to exist anymore.",
    ),
    include_branch_diffs: bool = typer.Option(
        False,
        "--include-branch-diffs",
        help="Also delete the diffs that track a branch over its lifetime, not only the named diffs.",
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt."),
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """Delete the stored diffs that are not frozen, for every branch or for a single one.

    By default only named diffs are deleted: diffs computed under a name for a given time range,
    which Infrahub also creates on its own. With --include-branch-diffs, the diffs tracking a branch
    over its lifetime are deleted too, except those of a merged branch, which could not be calculated
    again. A deleted branch diff is calculated again from the start of its branch the next time it is
    requested, and the conflict resolutions recorded in it are lost. Frozen diffs are always kept:
    they record what a closed or merged proposed change, or a merged or deleted branch, changed. The
    diffs of a branch are deleted once any diff update of that branch in progress has finished, and
    branch diffs once any merge in progress has finished.

    Raises:
        Exit: When the confirmation prompt is declined (raises typer.Exit to terminate the CLI
            command).

    """
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)

    console = Console()

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)

    try:
        initialize_lock()
        diff_repository = DiffRepository(
            db=dbdriver, deserializer=EnrichedDiffDeserializer(parent_adder=DiffParentNodeAdder())
        )
        planner = UnfrozenDiffDeletionPlanner(db=dbdriver, diff_repository=diff_repository)
        deleter = UnfrozenDiffDeleter(
            diff_repository=diff_repository, diff_locker=DiffLocker(), merge_locker=MergeLocker()
        )

        plan = await planner.plan(branch_name=branch, include_branch_diffs=include_branch_diffs)
        kind = "unfrozen diff" if include_branch_diffs else "unfrozen named diff"

        if plan.kept_root_uuids:
            console.print(
                f"[yellow]Keeping {len(plan.kept_root_uuids)} unfrozen diff root(s) paired with a frozen one: "
                f"{', '.join(plan.kept_root_uuids)}[/yellow]"
            )
        if plan.kept_merged_branch_root_uuids:
            console.print(
                f"[yellow]Keeping {len(plan.kept_merged_branch_root_uuids)} unfrozen diff root(s) of merged "
                f"branches, which cannot be calculated again: {', '.join(plan.kept_merged_branch_root_uuids)}[/yellow]"
            )
        if not plan.batches:
            console.print(f"No {kind} to delete.")
            return

        table = Table(title=f"{kind.capitalize()}s")
        table.add_column("Branch")
        table.add_column("Base branch")
        table.add_column("Diffs", justify="right")
        for batch in plan.batches:
            table.add_row(batch.diff_branch_name, batch.base_branch_name, str(len(batch.diffs)))
        console.print(table)

        if not yes and not typer.confirm(f"Delete these {plan.num_diffs} {kind}(s)?"):
            console.print("Aborted; no diff was deleted.")
            raise typer.Exit(code=1)

        wait_note = "Each branch waits for any diff update of it in progress to finish before its diffs are deleted"
        if any(batch.has_branch_diffs for batch in plan.batches):
            wait_note += ", and branch diffs wait for any merge in progress"
        console.print(f"{wait_note}.")
        await deleter.delete(plan=plan)
        console.print(f"[green]Deleted {plan.num_diffs} {kind}(s).[/green]")
    finally:
        await dbdriver.close()


@app.command(name="check-duplicate-schema-fields")
async def check_duplicate_schema_fields_cmd(
    ctx: typer.Context,
    fix: bool = typer.Option(False, help="Fix the duplicate schema fields on the default branch."),
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """Check for any duplicate schema attributes or relationships on the default branch.

    Raises:
        Exit: When duplicate schema fields are detected and not resolved (raises typer.Exit to terminate the CLI command).

    """
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)

    success = await clean_duplicate_schema_fields(db=dbdriver, fix=fix)
    if not success:
        raise typer.Exit(code=1)

    await dbdriver.close()


@app.command(name="ownership-report")
async def ownership_report_cmd(
    ctx: typer.Context,
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """List the data that the upgrade to node owners changes.

    The report lists the attributes that a repository owns, the attributes whose owner is not an account, an
    account group or a repository, the relationships whose links have owners, and the attributes with values that
    have `is_protected` set. It counts only open edges: an edge that the default branch closed after the start of
    a branch is not in the report, but that branch can still read it. Run this command before the upgrade. It
    changes no data.
    """
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)

    await ownership_report(db=dbdriver)

    await dbdriver.close()


@app.command(name="account-group-tree-report")
async def account_group_tree_report_cmd(
    ctx: typer.Context,
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """List the roles that accounts gain when the account group tree setting is on.

    With the setting `security.account_group_tree` on, a member of an account group also gets the roles of every
    account group above it. The report lists each account, each role that it gains and the parent group that gives
    the role. Run this command before you turn the setting on. It reads the default branch, it gives the same result
    with the setting on or off, and it changes no data.
    """
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)
    await initialize_registry(db=dbdriver)
    await initialize_internal_schema()
    default_branch = registry.get_branch_from_registry(branch=registry.default_branch)
    registry.schema.set_schema_branch(
        name=default_branch.name,
        schema=await registry.schema.load_schema_from_db(db=dbdriver, branch=default_branch),
    )

    await account_group_tree_report(db=dbdriver)

    await dbdriver.close()


@app.command(name="update-core-schema")
async def update_core_schema_cmd(
    ctx: typer.Context,
    debug: bool = typer.Option(False, help="Enable advanced logging and troubleshooting"),
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """Reload the internal core schema definition and apply schema-only migrations."""
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)
    os.environ["PREFECT_SERVER_ANALYTICS_ENABLED"] = "false"

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)

    with prefect_test_harness():
        await update_core_schema(
            db=dbdriver, candidate_builder=build_schema_candidate_builder(), initialize=True, debug=debug
        )

    await dbdriver.close()


@app.command()
async def constraint(
    ctx: typer.Context,
    action: ConstraintAction = typer.Argument(ConstraintAction.SHOW),
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """Manage Database Constraints.

    Raises:
        Exit: When the configured database type is not supported (raises typer.Exit to terminate the CLI command).

    """
    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)

    manager: ConstraintManagerBase | None = None
    if dbdriver.db_type == DatabaseType.NEO4J:
        manager = ConstraintManagerNeo4j.from_graph_schema(db=dbdriver, schema=GRAPH_SCHEMA)
    elif dbdriver.db_type == DatabaseType.MEMGRAPH:
        manager = ConstraintManagerMemgraph.from_graph_schema(db=dbdriver, schema=GRAPH_SCHEMA)
    else:
        print(f"Database type not supported : {dbdriver.db_type}")
        raise typer.Exit(1)

    if action == ConstraintAction.ADD:
        await manager.add()
    elif action == ConstraintAction.DROP:
        await manager.drop()

    constraints = await manager.list()

    console = Console()

    table = Table(title="Database Constraints")

    table.add_column("Name", justify="right", style="cyan", no_wrap=True)
    table.add_column("Label")
    table.add_column("Property")

    for item in constraints:
        table.add_row(item.item_name, item.item_label, item.property)

    console.print(table)

    await dbdriver.close()


@app.command()
async def index(
    ctx: typer.Context,
    action: IndexAction = typer.Argument(IndexAction.SHOW),
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """Manage Database Indexes."""
    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)
    if dbdriver.db_type is DatabaseType.MEMGRAPH:
        index_manager: IndexManagerBase = IndexManagerMemgraph(db=dbdriver)
    index_manager = IndexManagerNeo4j(db=dbdriver)

    index_manager.init(nodes=node_indexes, rels=rel_indexes)

    if action == IndexAction.ADD:
        await index_manager.add()
    elif action == IndexAction.DROP:
        await index_manager.drop()

    indexes = await index_manager.list()

    console = Console()

    table = Table(title="Database Indexes")

    table.add_column("Name", justify="right", style="cyan", no_wrap=True)
    table.add_column("Label")
    table.add_column("Property")
    table.add_column("Type")
    table.add_column("Entity Type")

    for item in indexes:
        table.add_row(
            item.name, item.label, ", ".join(item.properties), item.type.value.upper(), item.entity_type.value.upper()
        )

    console.print(table)

    await dbdriver.close()


async def detect_migration_to_run(
    current_graph_version: int, migration_number: int | str | None = None
) -> Sequence[BaseMigration]:
    """Return a sequence of migrations to apply to upgrade the database."""
    console = get_migration_console()
    migrations: list[BaseMigration] = []

    if migration_number:
        migration = get_migration_by_number(migration_number)
        migrations.append(migration)
        if current_graph_version > migration.minimum_version:
            console.log(f"Migration {migration_number} will be re-applied.")
        else:
            console.log(
                f"Migration {migration_number} needs to be applied. Run `infrahub db migrate` to apply all outstanding migrations."
            )
            return migrations

    migrations.extend(await get_graph_migrations(current_graph_version=current_graph_version))
    if not migrations:
        console.log(f"Database up-to-date (v{current_graph_version}), no migration to execute.")
        return []

    plural = "s" if len(migrations) != 1 else ""
    console.log(f"Database version: {current_graph_version}")
    console.log(f"Target version:   {GRAPH_VERSION}")
    console.log(f"Pending: {len(migrations)} migration{plural}")
    for migration in migrations:
        num = migration.number
        migration_type = _get_migration_type_name(migration)
        console.log(f"  {num:03d}  {_get_migration_display_name(migration):<50s} ({migration_type})")
    return migrations


def _validate_migration_sequence(migrations: Sequence[BaseMigration], current_graph_version: int) -> list[str]:
    """Run pre-flight checks on the migration sequence before executing.

    Returns a list of error messages. An empty list means all checks passed.
    """
    errors: list[str] = []

    if current_graph_version > GRAPH_VERSION:
        errors.append(
            f"Database version ({current_graph_version}) is ahead of the application version ({GRAPH_VERSION}). "
            "This may indicate a downgrade which is not supported."
        )

    # Check for gaps in the migration sequence
    expected_version = current_graph_version
    for migration in migrations:
        if migration.minimum_version > expected_version:
            errors.append(
                f"Migration gap detected: expected minimum_version {expected_version} "
                f"but migration '{migration.name}' requires {migration.minimum_version}"
            )
        expected_version = migration.minimum_version + 1

    return errors


async def migrate_database(
    db: InfrahubDatabase,
    migrations: Sequence[BaseMigration],
    initialize: bool = False,
    update_graph_version: bool = True,
    verbose: bool = False,
) -> bool:
    """Apply the latest migrations to the database, this function will print the status directly in the console.

    Returns a boolean indicating whether a migration failed or if all migrations succeeded.

    Args:
        db: The database object.
        migrations: Sequence of migrations to apply.
        initialize: Whether to initialize the registry before running migrations.
        update_graph_version: Whether to update the graph version after each migration.
        verbose: Whether the caller left the internal infrahub/prefect loggers unsuppressed.
            Only affects the hint shown on failure; per-migration progress is always printed.

    """
    if not migrations:
        return True

    if initialize:
        await initialize_registry(db=db)

    migration_console = get_migration_console()
    root_node = await get_root_node(db=db)

    # Pre-flight validation
    preflight_errors = _validate_migration_sequence(migrations, current_graph_version=root_node.graph_version)
    if preflight_errors:
        for error in preflight_errors:
            migration_console.log(f"{ERROR_BADGE} {error}")
        return False

    total_start = time.perf_counter()
    applied_count = 0

    migration_console.log("Applying migrations:")

    for migration in migrations:
        start = time.perf_counter()

        execution_result = await migration.execute(
            migration_input=MigrationInput(db=db, console=migration_console),
        )
        validation_result = None
        if execution_result.success:
            validation_result = await migration.validate_migration(db=db)

        elapsed = time.perf_counter() - start

        if execution_result.success and validation_result and validation_result.success:
            migration_console.log(f"  Applying {migration.name}... {APPLIED_BADGE} ({elapsed:.2f}s)")
            applied_count += 1
            if update_graph_version:
                root_node.graph_version = migration.minimum_version + 1
                await root_node.save(db=db)
        else:
            migration_num = migration.number
            migration_console.log(f"  Applying {migration.name}... {FAILED_BADGE} ({elapsed:.2f}s)")
            for error in execution_result.errors:
                migration_console.log(f"    Error: {error}")
            if validation_result and not validation_result.success:
                for error in validation_result.errors:
                    migration_console.log(f"    Error: {error}")
            if not verbose:
                migration_console.log(
                    f"    Hint: re-run with internal logs enabled: infrahub db migrate --migration-number {migration_num} --verbose"
                )
            return False

    total_elapsed = time.perf_counter() - total_start
    plural = "s" if applied_count != 1 else ""
    migration_console.log(f"Applied {applied_count} migration{plural} successfully in {total_elapsed:.2f}s")
    return True


async def check_core_schema_diff(db: InfrahubDatabase, candidate_builder: SchemaCandidateBuilder) -> CoreSchemaStatus:
    """Report whether the core schema update would change the core schema, printing why it would stop if it would."""
    default_branch = registry.get_branch_from_registry(branch=registry.default_branch)

    schema_default_branch = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    registry.schema.set_schema_branch(name=default_branch.name, schema=schema_default_branch)
    branch_schema = registry.schema.get_schema_branch(name=registry.default_branch)

    candidate = build_core_schema_candidate(branch_schema=branch_schema, candidate_builder=candidate_builder)
    if candidate is None:
        return CoreSchemaStatus.REFUSED
    if candidate.validation.diff.all:
        return CoreSchemaStatus.UPDATE_REQUIRED
    return CoreSchemaStatus.UP_TO_DATE


async def get_branches_needing_rebase(db: InfrahubDatabase) -> list[Branch]:
    """Return branches that need rebase without modifying their status."""
    branches = await Branch.get_list(
        db=db, limit=None, exclude_global=True, exclude_default=True, exclude_terminal=True
    )
    return [b for b in branches if b.graph_version != GRAPH_VERSION]


async def mark_branches_needing_rebase(db: InfrahubDatabase) -> list[Branch]:
    branches = await Branch.get_list(
        db=db, limit=None, exclude_global=True, exclude_default=True, exclude_terminal=True
    )

    state_store = RebaseBranchStateStore(db=db, branch_registry=registry)
    branches_needing_rebase: list[Branch] = []
    for branch in branches:
        if branch.graph_version == GRAPH_VERSION:
            continue

        await state_store.set_status_outside_rebase(branch=branch, status=BranchStatus.NEED_UPGRADE_REBASE)
        branches_needing_rebase.append(branch)

    return branches_needing_rebase


async def trigger_rebase_branches(db: InfrahubDatabase, branches: Sequence[Branch], heartbeat: WorkerHeartbeat) -> None:
    """Trigger rebase of non-default branches, also triggering migrations in the process.

    A branch whose rebase raises an error is reported as failed, and the next branch is rebased. The traceback of an
    error other than a refusal or a rollback, which leave the branch unchanged, is printed too, and the command then
    exits with an error after the last branch.

    Args:
        db: The database connection that loads the schema of each branch.
        branches: The branches to rebase.
        heartbeat: Writes the heartbeat of this process from the first rebase to the last one, so that a running worker
            keeps the locks of this process and reads its rebases as running.

    Raises:
        Exit: When the first heartbeat is not written, in which case no branch is rebased and each branch keeps its
            status, or when the rebase of a branch raised an unexpected error.

    """
    if not branches:
        return

    console = get_migration_console()
    console.log(
        f"Planning rebase and migrations for {len(branches)} {'branches' if len(branches) != 1 else 'branch'}: "
        f"{', '.join([b.name for b in branches])}"
    )

    async with heartbeat.beating() as has_beaten:
        if not has_beaten:
            console.log(
                "No branch was rebased, because this command did not write its heartbeat in the cache within "
                f"{heartbeat.first_beat_timeout_seconds:g} seconds. "
                f"Run 'infrahub upgrade --rebase-branches' again once the cache answers. {FAILED_BADGE}"
            )
            raise typer.Exit(1)
        names_of_unexpected_failures = [
            branch.name for branch in branches if await _rebase_branch_and_report(db=db, branch=branch)
        ]

    if names_of_unexpected_failures:
        nbr_failures = len(names_of_unexpected_failures)
        console.log(
            f"The rebase of {nbr_failures} {'branches' if nbr_failures != 1 else 'branch'} raised an unexpected error: "
            f"{', '.join(names_of_unexpected_failures)}. Read the errors above, then run "
            f"'infrahub upgrade --rebase-branches' again. {FAILED_BADGE}"
        )
        raise typer.Exit(1)


async def _rebase_branch_and_report(db: InfrahubDatabase, branch: Branch) -> bool:
    """Rebase a branch and print its result.

    Returns:
        Whether the rebase raised an error other than a refusal or a rollback, which leave the branch unchanged.

    """
    console = get_migration_console()
    if branch.graph_version == GRAPH_VERSION:
        console.log(
            f"Ignoring branch rebase and migrations for '{branch.name}' (ID: {branch.uuid}), it is already up-to-date"
        )
        return False

    try:
        await registry.schema.load_schema(db=db, branch=branch)
        await rebase_branch_during_upgrade(
            branch=branch.name,
            context=InfrahubContext.init(
                branch=branch, account=AccountSession(auth_type=AuthType.NONE, authenticated=False, account_id="")
            ),
        )
    # The rebase of a branch can raise any error, and the other branches do not depend on it.
    except Exception as exc:  # noqa: BLE001
        is_unexpected = isinstance(exc, (RebaseNotEndedError, RebaseEndedByAnotherWorkerError)) or not isinstance(
            exc, (ValidationError, MigrationFailureError)
        )
        if is_unexpected:
            # The command can hide the internal logs, so the console is the only place that always shows the error.
            console.print_exception()
        console.log(f"Rebased branch '{branch.name}' (ID: {branch.uuid}) {FAILED_BADGE}")
        return is_unexpected
    console.log(f"Rebased branch '{branch.name}' (ID: {branch.uuid}) {SUCCESS_BADGE}")
    return False


async def initialize_internal_schema() -> None:
    registry.schema = SchemaManager()
    schema = SchemaRoot(**internal_schema)
    registry.schema.register_schema(schema=schema)


def build_core_schema_root() -> SchemaRoot:
    """Return the internal schema, the core models and the deprecated models as one schema file, in that order."""
    return (
        SchemaRoot(**internal_schema)
        .merge(schema=SchemaRoot(**core_models))
        .merge(schema=SchemaRoot(**deprecated_models))
    )


def build_core_schema_candidate(
    branch_schema: SchemaBranch, candidate_builder: SchemaCandidateBuilder
) -> SchemaCandidate | None:
    """Build the candidate of the core schema update, or print on the migration console why it cannot be applied.

    Returns:
        The candidate, or None when it cannot be built or fails validation.

    """
    console = get_migration_console()
    # Any error stops the update, so one that the builder does not document is shown with its traceback.
    try:
        candidate = candidate_builder.from_schema_root(
            branch_schema=branch_schema,
            schema_root=build_core_schema_root(),
            default_branch_schema=branch_schema,
            enforce_update_support=False,
            clears=SchemaFieldClears(),
        )
    except Exception as exc:  # noqa: BLE001
        console.log(f"{ERROR_BADGE} | Unable to update the schema: {escape(error_text(exc))}")
        console.print_exception()
        return None

    if candidate.validation.errors:
        console.log(f"{ERROR_BADGE} | Unable to update the schema, due to failed validations")
        for error in candidate.validation.errors:
            console.log(escape(error.to_string()))
        return None
    return candidate


async def update_core_schema(
    db: InfrahubDatabase, candidate_builder: SchemaCandidateBuilder, initialize: bool = True, debug: bool = False
) -> None:
    """Update the core schema of Infrahub to the latest version, and store the update as a schema change on main.

    Raises:
        Exit: When the candidate schema cannot be built from its operations, schema validation fails, migration
            validation reports violations, or the schema update execution raises an exception (raises typer.Exit to
            terminate the CLI command).

    """
    # ----------------------------------------------------------
    # Initialize Schema and Registry
    # ----------------------------------------------------------
    if initialize:
        await initialize_registry(db=db)
        await initialize_internal_schema()
        build_component_registry()

    default_branch = registry.get_branch_from_registry(branch=registry.default_branch)

    # ----------------------------------------------------------
    # Load Current Schema from the database
    # ----------------------------------------------------------
    schema_default_branch = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    registry.schema.set_schema_branch(name=default_branch.name, schema=schema_default_branch)
    branch_schema = registry.schema.get_schema_branch(name=registry.default_branch)

    candidate = build_core_schema_candidate(branch_schema=branch_schema, candidate_builder=candidate_builder)
    if candidate is None:
        raise typer.Exit(1)

    result = candidate.validation
    if not result.diff.all:
        get_migration_console().log("Core Schema Up to date, nothing to update")
        return

    get_migration_console().log("Core Schema has diff, will need to be updated")
    if debug:
        result.diff.print()

    # ----------------------------------------------------------
    # Validate if the new schema is valid with the content of the database
    # ----------------------------------------------------------
    validate_migration_data = SchemaValidateMigrationData(
        branch=default_branch,
        schema_branch=candidate.schema,
        constraints=result.constraints,
        is_isolated=True,
    )
    responses = await schema_validate_migrations(message=validate_migration_data)
    error_messages = [message for response in responses for message in response.get_messages()]
    if error_messages:
        get_migration_console().log(f"{ERROR_BADGE} | Unable to update the schema, due to failed validations")
        for message in error_messages:
            get_migration_console().log(message)
        raise typer.Exit(1)

    # ----------------------------------------------------------
    # Update the schema and run migrations
    # ----------------------------------------------------------
    origin_schema = branch_schema.duplicate()

    # Update the internal schema
    schema_default_branch.load_schema(schema=SchemaRoot(**internal_schema))
    schema_default_branch.process()
    registry.schema.set_schema_branch(name=default_branch.name, schema=schema_default_branch)

    coordinator = SchemaUpdateCoordinator(
        db=db,
        schema_manager=registry.schema,
        rollbacker=GraphRollbacker(db=db),
        migration_runner=SchemaUpdateMigrationRunner(
            executor=MigrationExecutor.DIRECT, record_store=build_schema_change_repository(db=db)
        ),
    )
    runner = build_schema_change_application_runner(
        db=db, executor=coordinator, default_branch_name=registry.default_branch
    )

    try:
        await runner.run(
            branch=default_branch,
            origin_schema=origin_schema,
            candidate=candidate,
            at=Timestamp(),
            user_id=SYSTEM_USER_ID,
            source=SchemaChangeSource.CORE_SCHEMA_UPDATE,
            migrations_run=DirectMigrations(),
        )
    except Exception as exc:
        get_migration_console().log(f"{ERROR_BADGE} | Schema update failed: {escape(error_text(exc))}")
        raise typer.Exit(1) from exc

    message = f"{SUCCESS_BADGE} | Core Schema updated successfully"

    branches = await get_branches_needing_rebase(db=db)
    if branches:
        branch_names = ", ".join(b.name for b in branches)
        message += f". Make sure to rebase the following branches: {branch_names}"
    get_migration_console().log(message)
    if debug:
        get_migration_console().log(f"New schema hash: {default_branch.active_schema_hash.main}")


@app.command(name="selected-export")
async def selected_export_cmd(
    ctx: typer.Context,
    kinds: list[str] = typer.Option([], help="Node kinds to export"),  # noqa: B008
    uuids: list[str] = typer.Option([], help="UUIDs of nodes to export"),  # noqa: B008
    query_limit: int = typer.Option(1000, help="Maximum batch size of export query"),
    export_dir: Path = typer.Option(Path("infrahub-exports"), help="Path of directory to save exports"),  # noqa: B008
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """Export database structure of selected nodes from the database without any actual data."""
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)

    await selected_export(db=dbdriver, kinds=kinds, uuids=uuids, export_dir=export_dir, query_limit=query_limit)

    await dbdriver.close()


async def selected_export(
    db: InfrahubDatabase,
    kinds: list[str],
    uuids: list[str],
    export_dir: Path,
    query_limit: int = 1000,
) -> Path:
    query = """
// --------------
// filter nodes
// --------------
MATCH (n:Node)
WHERE ($kinds IS NULL OR size($kinds) = 0 OR any(l IN labels(n) WHERE l in $kinds))
AND ($uuids IS NULL OR size($uuids) = 0 OR n.uuid IN $uuids)
WITH n
// --------------
// pagination
// --------------
ORDER BY %(id_func)s(n)
SKIP toInteger($offset)
LIMIT toInteger($limit)
CALL (n) {
    // --------------
    // get all the nodes and edges linked to this node up to 2 steps away, excluding IS_PART_OF
    // --------------
    MATCH (n)-[r1]-(v1)-[r2]-(v2)
    WHERE type(r1) <> "IS_PART_OF"
    WITH collect([v1, v2]) AS vertex_pairs, collect([r1, r2]) AS edge_pairs
    WITH reduce(
        vertices = [], v_pair IN vertex_pairs |
        CASE
            WHEN NOT v_pair[0] IN vertices AND NOT v_pair[1] IN vertices THEN vertices + v_pair
            WHEN NOT v_pair[0] IN vertices THEN vertices + [v_pair[0]]
            WHEN NOT v_pair[1] IN vertices THEN vertices + [v_pair[1]]
            ELSE vertices
        END
    ) AS vertices,
    reduce(
        edges = [], e_pair IN edge_pairs |
        CASE
            WHEN NOT e_pair[0] IN edges AND NOT e_pair[1] IN edges THEN edges + e_pair
            WHEN NOT e_pair[0] IN edges THEN edges + [e_pair[0]]
            WHEN NOT e_pair[1] IN edges THEN edges + [e_pair[1]]
            ELSE edges
        END
    ) AS edges
    RETURN vertices, edges
}
// --------------
// include the root and IS_PART_OF edges
// --------------
OPTIONAL MATCH (n)-[root_edge:IS_PART_OF]->(root:Root)
WITH n, vertices, edges, root, collect(root_edge) AS root_edges
WITH n, edges + root_edges AS edges, CASE
    WHEN root IS NOT NULL THEN vertices + [n, root]
    ELSE vertices + [n]
END AS vertices
RETURN vertices, edges
    """ % {"id_func": db.get_id_function_name()}
    timestamp_str = get_timestamp_string()
    export_dir /= Path(f"export-{timestamp_str}")
    if not export_dir.exists():
        export_dir.mkdir(parents=True)
    vertex_path = export_dir / Path("vertices.csv")
    vertex_path.touch(exist_ok=True)
    edge_path = export_dir / Path("edges.csv")
    edge_path.touch(exist_ok=True)

    graph_node_schemas = (
        GraphNodeProperties,
        GraphRelationshipProperties,
        GraphAttributeProperties,
        GraphLineageSetProperties,
    )
    graph_vertex_properties = set()
    for graph_node_schema in graph_node_schemas:
        for field_name, field_info in graph_node_schema.model_fields.items():
            property_name = field_info.alias or field_name
            graph_vertex_properties.add(property_name)

    graph_edge_schemas = (GraphRelationshipIsPartOf, GraphRelationshipDefault)
    graph_edge_properties = set()
    for graph_edge_schema in graph_edge_schemas:
        for field_name, field_info in graph_edge_schema.model_fields.items():
            property_name = field_info.alias or field_name
            graph_edge_properties.add(property_name)

    all_db_ids: set[str] = set()
    has_more_data = True
    limit = query_limit
    offset = 0

    with vertex_path.open(mode="w") as vertex_file, edge_path.open(mode="w") as edge_file:
        vertex_field_names = ["db_id", "labels"] + sorted(graph_vertex_properties)
        vertex_csv_writer = DictWriter(vertex_file, fieldnames=vertex_field_names)
        vertex_csv_writer.writeheader()
        edge_field_names = ["db_id", "edge_type", "start_node_id", "end_node_id"] + sorted(graph_edge_properties)
        edge_csv_writer = DictWriter(edge_file, fieldnames=edge_field_names)
        edge_csv_writer.writeheader()

        while has_more_data:
            get_migration_console().print("Retrieving batch of vertices and edges...", end="")
            results = await db.execute_query(
                query=query,
                params={"kinds": kinds, "uuids": uuids, "limit": limit, "offset": offset},
            )
            get_migration_console().print("done. ", end="")
            has_more_data = len(results) >= limit
            offset += limit

            get_migration_console().print("Writing batch to export files...", end="")
            for result in results:
                vertices = result.get("vertices")
                for vertex in vertices:
                    if vertex.element_id in all_db_ids:
                        continue
                    serial_vertex = {
                        "db_id": vertex.element_id,
                        "labels": ujson.dumps(list(vertex.labels)),
                    }
                    for property_name in graph_vertex_properties:
                        if value := vertex.get(property_name):
                            serial_vertex[property_name] = value
                    vertex_csv_writer.writerow(serial_vertex)
                    all_db_ids.add(vertex.element_id)

                edges = result.get("edges")
                for edge in edges:
                    if edge.element_id in all_db_ids:
                        continue
                    serial_edge = {
                        "db_id": edge.element_id,
                        "edge_type": edge.type,
                        "start_node_id": edge.start_node.element_id,
                        "end_node_id": edge.end_node.element_id,
                    }
                    for property_name in graph_edge_properties:
                        if value := edge.get(property_name):
                            serial_edge[property_name] = value
                    edge_csv_writer.writerow(serial_edge)
                    all_db_ids.add(edge.element_id)
            get_migration_console().log("done.")

    get_migration_console().log(f"{SUCCESS_BADGE} Export complete")
    get_migration_console().log(f"Export directory is here: {export_dir.absolute()}")
    return export_dir


@app.command(name="load-export", hidden=True)
async def load_export_cmd(
    ctx: typer.Context,
    export_dir: Path = typer.Argument(help="Path to export directory"),
    query_limit: int = typer.Option(1000, help="Maximum batch size of import query"),
    config_file: str = typer.Argument("infrahub.toml", envvar="INFRAHUB_CONFIG"),
) -> None:
    """Load an anonymized export produced by `db selected-export` into Neo4j.

    Intended only for analysis of selected-export output — not a general
    backup/restore mechanism.
    """
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)

    config.load_and_exit(config_file_name=config_file)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)

    await load_export(db=dbdriver, export_dir=export_dir, query_limit=query_limit)

    await dbdriver.close()


async def load_vertices(
    db: InfrahubDatabase, vertex_labels: list[str], vertex_dicts: list[dict[str, str | int | bool | None]]
) -> None:
    vertex_import_query = """
UNWIND $vertices AS vertex
CREATE (v:ImportNode:%(node_labels)s {db_id: vertex.db_id})
SET v = vertex
    """ % {"node_labels": ":".join(vertex_labels)}
    get_migration_console().print(f"Loading {len(vertex_dicts)} {vertex_labels} nodes...", end="")
    await db.execute_query(query=vertex_import_query, params={"vertices": vertex_dicts})
    get_migration_console().log("done")


async def load_edges(
    db: InfrahubDatabase, edge_type: str, edge_dicts: list[dict[str, str | int | bool | None]]
) -> None:
    edges_import_query = """
UNWIND $edges AS edge
MATCH (a:ImportNode) WHERE a.db_id = toString(edge.start_node_id)
MATCH (b:ImportNode) WHERE b.db_id = toString(edge.end_node_id)
CREATE (a)-[e:%(edge_type)s]->(b)
SET e = edge.properties
    """ % {"edge_type": edge_type}
    get_migration_console().print(f"Loading {len(edge_dicts)} {edge_type} edges...", end="")
    await db.execute_query(query=edges_import_query, params={"edges": edge_dicts})
    get_migration_console().log("done")


async def load_export(db: InfrahubDatabase, export_dir: Path, query_limit: int = 1000) -> None:
    if not export_dir.exists():
        get_migration_console().log(f"{ERROR_BADGE} {export_dir} does not exist")
        raise typer.Exit(1)
    if not export_dir.is_dir():
        get_migration_console().log(f"{ERROR_BADGE} {export_dir} is not a directory")
        raise typer.Exit(1)
    vertex_file: Path | None = None
    edge_file: Path | None = None

    for export_file in export_dir.glob("*.csv"):
        if export_file.name == "vertices.csv":
            vertex_file = export_file
        elif export_file.name == "edges.csv":
            edge_file = export_file
    if not vertex_file or not vertex_file.exists() or not vertex_file.is_file():
        get_migration_console().log(f"{ERROR_BADGE} File 'vertices.csv' does not exist in the export directory")
        raise typer.Exit(1)
    if not edge_file or not edge_file.exists() or not edge_file.is_file():
        get_migration_console().log(f"{ERROR_BADGE} File 'edges.csv' does not exist in the export directory")
        raise typer.Exit(1)

    # index massively improves time required to load a large export
    create_index_query = "CREATE RANGE INDEX import_node_db_id IF NOT EXISTS FOR (v:ImportNode) ON (v.db_id)"
    await db.execute_query(query=create_index_query)

    get_migration_console().log("Loading vertices...")
    vertices_by_labels_map: dict[frozenset[str], list[dict[str, Any]]] = defaultdict(list)
    with vertex_file.open() as file:
        csv_reader = DictReader(file)
        for vertex_row in csv_reader:
            labels = frozenset(ujson.loads(vertex_row["labels"]))
            cleaned_row = {k: v for k, v in vertex_row.items() if k != "labels" and v}
            vertices_by_labels_map[labels].append(cleaned_row)
            # once a group of vertices meets the query_limit, save them to the database and delete them from memory
            if len(vertices_by_labels_map[labels]) >= query_limit:
                await load_vertices(db=db, vertex_labels=list(labels), vertex_dicts=vertices_by_labels_map[labels])
                vertices_by_labels_map[labels] = []

        for labels, vertex_rows in vertices_by_labels_map.items():
            await load_vertices(db=db, vertex_labels=list(labels), vertex_dicts=vertex_rows)
    get_migration_console().log("Vertices loaded")

    get_migration_console().log("Loading edges...")
    edges_by_type_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    with edge_file.open() as file:
        csv_reader = DictReader(file)
        for edge_row in csv_reader:
            edge_type = edge_row["edge_type"]

            edge_properties = {}
            edge_dict = {}
            for k, v in edge_row.items():
                if k == "edge_type" or not v:
                    continue
                if k in {"start_node_id", "end_node_id"}:
                    edge_dict[k] = v
                else:
                    edge_properties[k] = v
            edge_dict["properties"] = edge_properties
            edges_by_type_map[edge_type].append(edge_dict)
            # once a group of edges meets the query_limit, save them to the database and delete them from memory
            if len(edges_by_type_map[edge_type]) >= query_limit:
                await load_edges(db=db, edge_type=edge_type, edge_dicts=edges_by_type_map[edge_type])
                edges_by_type_map[edge_type] = []

        for edge_type, edge_dicts in edges_by_type_map.items():
            await load_edges(db=db, edge_type=edge_type, edge_dicts=edge_dicts)
    get_migration_console().log("Edges loaded")
    get_migration_console().log(f"{SUCCESS_BADGE} Export loaded")


@app.command(name="check")
async def check_cmd(
    ctx: typer.Context,
    output_dir: Path = typer.Option(  # noqa: B008
        None, help="Directory to save detailed check results (defaults to infrahub_db_check_YYYYMMDD-HHMMSS)"
    ),
    config_file: str = typer.Option(
        "infrahub.toml", envvar="INFRAHUB_CONFIG", help="Location of the configuration file to use for Infrahub"
    ),
) -> None:
    """Run database sanity checks and output the results to the CSV files."""
    logging.getLogger("infrahub").setLevel(logging.WARNING)
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("prefect").setLevel(logging.ERROR)

    config.load_and_exit(config_file_name=config_file)

    # Create output directory if not specified
    if output_dir is None:
        timestamp_str = get_timestamp_string()
        output_dir = Path(f"infrahub_db_check_{timestamp_str}")

    if not output_dir.exists():
        output_dir.mkdir(parents=True)

    context: CliContext = ctx.obj
    dbdriver = await context.init_db(retry=1)

    await run_database_checks(db=dbdriver, output_dir=output_dir)

    await dbdriver.close()


async def run_database_checks(db: InfrahubDatabase, output_dir: Path) -> None:
    """Run a series of database health checks and output the results to the terminal.

    Args:
        db: The database object.
        output_dir: Directory to save detailed check results.

    """
    get_migration_console().log("Running database health checks...")

    # Check 1: Duplicate active relationships
    get_migration_console().log("\n[bold cyan]Check 1: Duplicate Active Relationships[/bold cyan]")
    duplicate_active_rels_query = """
    MATCH (a:Node)-[e1:IS_RELATED {status: "active"}]-(r:Relationship)-[e2:IS_RELATED {branch: e1.branch, status: "active"}]-(b:Node)
    WHERE a.uuid < b.uuid
    AND e1.to IS NULL
    AND e2.to IS NULL
    WITH DISTINCT a.uuid AS a_uuid,
        b.uuid AS b_uuid,
        r.name AS r_name,
        e1.branch AS branch,
        CASE
        WHEN startNode(e1) = a AND startNode(e2) = r THEN "out"
            WHEN startNode(e1) = r AND startNode(e2) = b THEN "in"
            ELSE "bidir"
        END AS direction,
        count(*) AS num_paths,
        collect(DISTINCT a.kind) AS a_kinds,
        collect(DISTINCT b.kind) AS b_kinds
    WHERE num_paths > 1
    RETURN a_uuid, a_kinds, b_uuid, b_kinds, r_name, branch, direction, num_paths
    """

    results = await db.execute_query(query=duplicate_active_rels_query)
    if results:
        get_migration_console().log(f"[red]Found {len(results)} duplicate active relationships[/red]")
        # Write detailed results to file
        output_file = output_dir / "duplicate_active_relationships.csv"
        with output_file.open(mode="w", newline="") as f:
            writer = DictWriter(
                f, fieldnames=["a_uuid", "a_kinds", "b_uuid", "b_kinds", "r_name", "branch", "direction", "num_paths"]
            )
            writer.writeheader()
            for result in results:
                writer.writerow(dict(result))
        get_migration_console().log(f"  Detailed results written to: {output_file}")
    else:
        get_migration_console().log(f"{SUCCESS_BADGE} No duplicate active relationships found")

    # Check 2: Duplicated relationship nodes
    get_migration_console().log("\n[bold cyan]Check 2: Duplicated Relationship Nodes[/bold cyan]")
    duplicate_rel_nodes_query = """
    MATCH (r:Relationship)
    WITH r.uuid AS r_uuid, COUNT(*) AS num_rels
    WHERE num_rels > 1
    MATCH (n:Node)-[:IS_RELATED]-(r:Relationship {uuid: r_uuid})
    WITH DISTINCT r_uuid, n.uuid AS n_uuid, n.kind AS n_kind
    WITH r_uuid, collect([n_uuid, n_kind]) AS node_details
    RETURN r_uuid, node_details
    """

    results = await db.execute_query(query=duplicate_rel_nodes_query)
    if results:
        get_migration_console().log(f"[red]Found {len(results)} duplicated relationship nodes[/red]")
        # Write detailed results to file
        output_file = output_dir / "duplicated_relationship_nodes.csv"
        with output_file.open(mode="w", newline="") as f:
            writer = DictWriter(f, fieldnames=["r_uuid", "node_details"])
            writer.writeheader()
            for result in results:
                writer.writerow(dict(result))
        get_migration_console().log(f"  Detailed results written to: {output_file}")
    else:
        get_migration_console().log(f"{SUCCESS_BADGE} No duplicated relationship nodes found")

    # Check 3: Duplicated edges
    get_migration_console().log("\n[bold cyan]Check 3: Duplicated Edges[/bold cyan]")
    duplicate_edges_query = """
    MATCH (a)
    CALL (a) {
        MATCH (a)-[e]->(b)
        WHERE elementId(a) < elementId(b)
        WITH DISTINCT a, b, type(e) AS e_type, count(*) AS total_num_edges
        WHERE total_num_edges > 1
        MATCH (a)-[e]->(b)
        WHERE type(e) = e_type
        WITH
            elementId(a) AS a_id,
            labels(a) AS a_labels,
            elementId(b) AS b_id,
            labels(b) AS b_labels,
            type(e) AS e_type,
            e.branch AS branch,
            e.status AS status,
            e.from AS time,
            collect(e) AS edges
        WITH a_id, a_labels, b_id, b_labels, e_type, branch, status, time, size(edges) AS num_edges
        WHERE num_edges > 1
        WITH a_id, a_labels, b_id, b_labels, e_type, branch, status, time, num_edges
        RETURN a_id, a_labels, b_id, b_labels, e_type, branch, status, time, num_edges
    }
    RETURN a_id, a_labels, b_id, b_labels, e_type, branch, status, time, num_edges
    """

    results = await db.execute_query(query=duplicate_edges_query)
    if results:
        get_migration_console().log(f"[red]Found {len(results)} sets of duplicated edges[/red]")
        # Write detailed results to file
        output_file = output_dir / "duplicated_edges.csv"
        with output_file.open(mode="w", newline="") as f:
            writer = DictWriter(
                f,
                fieldnames=["a_id", "a_labels", "b_id", "b_labels", "e_type", "branch", "status", "time", "num_edges"],
            )
            writer.writeheader()
            for result in results:
                writer.writerow(dict(result))
        get_migration_console().log(f"  Detailed results written to: {output_file}")
    else:
        get_migration_console().log(f"{SUCCESS_BADGE} No duplicated edges found")

    # Check 4: Orphaned Relationships
    get_migration_console().log("\n[bold cyan]Check 4: Orphaned Relationships[/bold cyan]")
    orphaned_rels_query = """
    MATCH (r:Relationship)-[:IS_RELATED]-(peer:Node)
    WITH DISTINCT r, peer
    WITH r, count(*) AS num_peers
    WHERE num_peers < 2
    MATCH (r)-[e:IS_RELATED]-(peer:Node)
    RETURN DISTINCT
        r.name AS r_name,
        e.branch AS branch,
        e.status AS status,
        e.from AS from_time,
        e.to AS to_time,
        peer.uuid AS peer_uuid,
        peer.kind AS peer_kind
    """
    results = await db.execute_query(query=orphaned_rels_query)
    if results:
        get_migration_console().log(f"[red]Found {len(results)} orphaned Relationships[/red]")
        # Write detailed results to file
        output_file = output_dir / "orphaned_relationships.csv"
        with output_file.open(mode="w", newline="") as f:
            writer = DictWriter(
                f,
                fieldnames=["r_name", "branch", "status", "from_time", "to_time", "peer_uuid", "peer_kind"],
            )
            writer.writeheader()
            for result in results:
                writer.writerow(dict(result))
        get_migration_console().log(f"  Detailed results written to: {output_file}")
    else:
        get_migration_console().log(f"{SUCCESS_BADGE} No orphaned relationships found")

    get_migration_console().log(f"\n{SUCCESS_BADGE} Database health checks completed")
    get_migration_console().log(f"Detailed results saved to: {output_dir.absolute()}")
