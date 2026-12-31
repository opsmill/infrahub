from __future__ import annotations

from typing import TYPE_CHECKING

from prefect import flow, task
from prefect.cache_policies import NONE
from prefect.logging import get_run_logger
from prefect.utilities.annotations import quote

from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.diff.parent_node_adder import DiffParentNodeAdder
from infrahub.core.diff.repository.deserializer import EnrichedDiffDeserializer
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.migrations import MIGRATION_MAP
from infrahub.core.migrations.schema.node_scope import MigrationNodeScopeResolver, MigrationScopeSelector
from infrahub.core.migrations.schema.runner import SchemaMigrationRunner
from infrahub.core.migrations.schema.scheduler import MigrationScheduler
from infrahub.core.migrations.shared import MigrationInput, SchemaMigration
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.constants import SCHEMA_APPLY_MIGRATIONS_FLOW_RUN_NAME
from infrahub.core.schema_change.factory import build_migration_recorder
from infrahub.workers.dependencies import get_database
from infrahub.workflows.utils import add_branch_tag

from .models import SchemaApplyMigrationData, SchemaMigrationPathResponseData

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.models import SchemaUpdateMigrationInfo
    from infrahub.core.path import SchemaPath
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase


def build_schema_migration(
    migration_name: str, schema_path: SchemaPath, previous_schema: SchemaBranch, new_schema: SchemaBranch
) -> SchemaMigration:
    """Return the migration of a schema path, built from the schemas before and after a schema update.

    Raises:
        ValueError: If no migration class is registered under `migration_name`, or the schema before the update does
            not hold the kind of the path.

    """
    migration_class = MIGRATION_MAP.get(migration_name)
    if not migration_class:
        raise ValueError(f"Unable to find the migration class for {migration_name}")

    return migration_class.from_schemas(schema_path=schema_path, previous_schema=previous_schema, new_schema=new_schema)


MAX_CONCURRENT_MIGRATION_GROUPS = 5


class TaskSchemaPathMigrator:
    """Apply one migration as a Prefect task."""

    def __init__(self, database: InfrahubDatabase, scope_selector: MigrationScopeSelector) -> None:
        self.database = database
        self.scope_selector = scope_selector

    async def migrate(
        self, migration: SchemaUpdateMigrationInfo, data: SchemaApplyMigrationData, node_ids: list[str] | None
    ) -> SchemaMigrationPathResponseData:
        scoped_node_ids = (
            self.scope_selector.scope_for(migration=migration, data=data, node_ids=node_ids)
            if node_ids is not None
            else None
        )

        return await schema_path_migrate(
            branch=data.branch,
            migration_name=migration.migration_name,
            migration=build_schema_migration(
                migration_name=migration.migration_name,
                schema_path=migration.path,
                previous_schema=data.previous_schema,
                new_schema=data.new_schema,
            ),
            database=self.database,
            user_id=data.user_id,
            at=data.at,
            node_ids=quote(scoped_node_ids) if scoped_node_ids is not None else None,
            operation_ats=data.operation_ats,
            new_schema_branch=quote(data.new_schema),
        )


@flow(name="schema_apply_migrations", flow_run_name=SCHEMA_APPLY_MIGRATIONS_FLOW_RUN_NAME, persist_result=True)
async def schema_apply_migrations(message: SchemaApplyMigrationData) -> list[str]:
    await add_branch_tag(branch_name=message.branch.name)
    log = get_run_logger()

    database = await get_database()

    async with database.start_session() as db:
        diff_repository = DiffRepository(
            db=db, deserializer=EnrichedDiffDeserializer(parent_adder=DiffParentNodeAdder())
        )
        runner = SchemaMigrationRunner(
            scheduler=MigrationScheduler(migration_classes=MIGRATION_MAP),
            migrator=TaskSchemaPathMigrator(database=database, scope_selector=MigrationScopeSelector()),
            recorder=build_migration_recorder(db=db, step_id=message.step_id),
            scope_resolver=MigrationNodeScopeResolver(db=db, diff_repository=diff_repository),
            max_concurrent_groups=MAX_CONCURRENT_MIGRATION_GROUPS,
            log=log,
        )
        return await runner.run(data=message)


def _unquote[T](value: object, expected_type: type[T]) -> T | None:
    """Return the value of a task argument, which a call outside the task engine leaves inside the annotation that keeps Prefect from walking it.

    Raises:
        TypeError: When the value is not of the expected type.

    """
    unwrapped = value.unwrap() if isinstance(value, quote) else value
    if unwrapped is None:
        return None
    if not isinstance(unwrapped, expected_type):
        raise TypeError(f"Expected a {expected_type.__name__} task argument, got a {type(unwrapped).__name__}")
    return unwrapped


@task(
    name="schema-path-migrate",
    task_run_name="Migrate Schema Path {migration_name} on {branch.name}",
    description="Apply a given migration to the database",
    retries=3,
    cache_policy=NONE,
)
async def schema_path_migrate(
    branch: Branch,
    migration_name: str,
    migration: SchemaMigration,
    database: InfrahubDatabase,
    at: Timestamp,
    user_id: str = SYSTEM_USER_ID,
    node_ids: list[str] | quote | None = None,
    operation_ats: list[Timestamp] | None = None,
    new_schema_branch: SchemaBranch | quote | None = None,
) -> SchemaMigrationPathResponseData:
    """Run one schema migration on the nodes in `node_ids`, or on every node when it is `None`.

    A caller wraps `node_ids` and `new_schema_branch` in an annotation that keeps Prefect from walking them.

    Args:
        migration_name: The name that the schema load gives the migration, which several names share one class for.
        operation_ats: The timestamps of the earlier writes of the same operation, whose vertices keep their previous
            metadata.
        new_schema_branch: The schema of the branch after the change, which the migration reads for the kinds other
            than its own.

    """
    log = get_run_logger()
    scoped_node_ids = _unquote(value=node_ids, expected_type=list)
    given_schema_branch = _unquote(value=new_schema_branch, expected_type=SchemaBranch)

    async with database.start_session() as db:
        node_schema = migration.new_node_schema or migration.previous_node_schema
        node_kind = node_schema.kind if node_schema else None

        node_scope = f"on {len(scoped_node_ids)} nodes" if scoped_node_ids is not None else "on all nodes"
        log.info(
            f"Migration for {node_kind} starting {migration.schema_path.get_path()} {node_scope}",
        )
        execution_result = await migration.execute(
            migration_input=MigrationInput(
                db=db,
                at=at,
                user_id=user_id,
                operation_ats=list(operation_ats or []),
                node_ids=frozenset(scoped_node_ids) if scoped_node_ids is not None else None,
                new_schema_branch=given_schema_branch,
            ),
            branch=branch,
        )

        log.info(f"Migration completed for {migration_name}")
        log.debug(f"execution_result {execution_result}")

        return SchemaMigrationPathResponseData(
            migration_name=migration_name,
            schema_path=migration.schema_path,
            errors=execution_result.errors,
            nbr_migrations_executed=execution_result.nbr_migrations_executed,
        )
