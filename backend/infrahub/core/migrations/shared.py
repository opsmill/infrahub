from __future__ import annotations

import dataclasses
import logging
from collections.abc import Sequence  # noqa: TC003  needed for pydantic
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field
from rich.console import Console

from infrahub.core import registry
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.migrations.schema.phases import MigrationPhase  # noqa: TC001
from infrahub.core.path import SchemaPath  # noqa: TC001
from infrahub.core.query import Query  # noqa: TC001
from infrahub.core.schema import MainSchemaTypes  # noqa: TC001
from infrahub.core.timestamp import Timestamp
from infrahub.database import is_retriable_db_error, retry_db_transaction
from infrahub.exceptions import SchemaNotFoundError

from .query import MigrationBaseQuery  # noqa: TC001
from .query.selection import MigrationKindCount

if TYPE_CHECKING:
    from collections.abc import Generator

    from infrahub.core.branch import Branch
    from infrahub.core.schema import AttributeSchema, RelationshipSchema
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

MIGRATION_LOG_TIME_FORMAT = "[%Y-%m-%d %H:%M:%S]"
_migration_console: Console | None = None


def get_migration_console() -> Console:
    global _migration_console

    if _migration_console is None:
        _migration_console = Console(
            log_time_format=MIGRATION_LOG_TIME_FORMAT,
            log_path=False,
        )

    return _migration_console


@contextmanager
def suppress_internal_logs() -> Generator[None]:
    """Temporarily suppress noisy internal logs during migrations and rebase.

    Some operations (schema loading, validator determiner) emit error/warning messages that are harmless during upgrade but confuse operators. This
    context manager raises the logger thresholds to CRITICAL for the duration.
    """
    loggers = [logging.getLogger(name) for name in ("infrahub", "prefect")]
    previous_levels = [logger.level for logger in loggers]
    for logger in loggers:
        logger.setLevel(logging.CRITICAL)
    try:
        yield
    finally:
        for logger, level in zip(loggers, previous_levels, strict=True):
            logger.setLevel(level)


def find_previous_attribute_schema(
    previous_schema: MainSchemaTypes, attribute: AttributeSchema
) -> AttributeSchema | None:
    """Return the previous version of an attribute: the one with the same ID, so that a renamed attribute is found.

    Falls back to the attribute with the same name.
    """
    attribute_id = attribute.id or attribute.source_attribute_id
    if attribute_id:
        for previous_attribute in previous_schema.attributes:
            if attribute_id in {previous_attribute.id, previous_attribute.source_attribute_id}:
                return previous_attribute
    return previous_schema.get_attribute_or_none(name=attribute.name)


class MigrationResult(BaseModel):
    errors: list[str] = Field(default_factory=list)
    nbr_migrations_executed: int = 0

    @property
    def success(self) -> bool:
        if not self.errors:
            return True

        return False


class BaseMigration(BaseModel):
    """Common base for all graph migration types."""

    name: str = Field(..., description="Name of the migration")
    description: str = Field(..., description="Human-readable description of what this migration does")
    minimum_version: int = Field(..., description="Minimum version of the graph to execute this migration")

    @property
    def number(self) -> int:
        """The migration number, derived from the class name (e.g. 67 from Migration067).

        Raises:
            ValueError: If the class name does not start with the ``Migration`` prefix.

        """
        cls_name = type(self).__name__
        prefix = "Migration"
        if not cls_name.startswith(prefix):
            raise ValueError(f"Class {cls_name!r} does not follow the Migration{{NNN}} naming convention")
        return int(cls_name[len(prefix) :])

    @classmethod
    def init(cls, **kwargs: Any) -> Self:
        return cls(**kwargs)

    async def validate_migration(self, db: InfrahubDatabase) -> MigrationResult:
        raise NotImplementedError()

    async def execute(self, migration_input: MigrationInput) -> MigrationResult:
        raise NotImplementedError()


@dataclass
class MigrationInput:
    db: InfrahubDatabase
    at: Timestamp = field(default_factory=Timestamp)
    user_id: str = SYSTEM_USER_ID
    console: Console = field(default_factory=get_migration_console)
    operation_ats: list[Timestamp] = field(default_factory=list)
    node_ids: frozenset[str] | None = None
    new_schema_branch: SchemaBranch | None = None
    """The schema of the branch after the change, for a migration that reads another kind than the one it is built with."""

    def get_new_schema_branch(self) -> SchemaBranch:
        """Return the schema of the branch after the change.

        Raises:
            ValueError: When the input holds no schema.

        """
        if self.new_schema_branch is None:
            raise ValueError("The migration reads the schema of other kinds, and its input holds no schema")
        return self.new_schema_branch


def _should_propagate(db: InfrahubDatabase, exc: BaseException) -> bool:
    """Whether a query error must bubble out to be retried rather than recorded as a failure.

    A replayable error inside a transaction must reach the transaction owner: recording it would
    leave the commit to fail with a non-retryable TransactionError and the replay would never happen.
    Outside a transaction there is no owner, so the error is recorded as a migration failure instead.
    """
    return db.is_transaction and is_retriable_db_error(exc)


class DerivedSchemaPair(BaseModel):
    """A Profile or Template schema generated from a node, before and after a schema update."""

    model_config = ConfigDict(arbitrary_types_allowed=True)
    previous: MainSchemaTypes
    new: MainSchemaTypes


class SchemaMigration(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    phase: ClassVar[MigrationPhase]
    name: str = Field(..., description="Name of the migration")
    queries: Sequence[type[MigrationBaseQuery]] = Field(
        ..., description="List of queries to execute for this migration"
    )

    new_node_schema: MainSchemaTypes | None = None
    previous_node_schema: MainSchemaTypes | None = None
    derived_schemas: list[DerivedSchemaPair] = Field(
        default_factory=list,
        description="Profile/Template schemas generated from the node",
    )
    schema_path: SchemaPath

    @classmethod
    def get_changed_kinds(
        cls, schema_path: SchemaPath, previous_schema: SchemaBranch, new_schema: SchemaBranch
    ) -> frozenset[str]:
        """Return the kinds whose vertices the migration of this schema path can change."""
        changed_kinds = previous_schema.get_dependent_kinds(
            name=schema_path.schema_kind
        ) | new_schema.get_dependent_kinds(name=schema_path.schema_kind)
        previous_node_schema = cls.get_previous_node_schema(
            schema_path=schema_path, previous_schema=previous_schema, new_schema=new_schema
        )
        if previous_node_schema is None:
            return changed_kinds
        return changed_kinds | previous_schema.get_dependent_kinds(name=previous_node_schema.kind)

    @staticmethod
    def get_previous_node_schema(
        schema_path: SchemaPath, previous_schema: SchemaBranch, new_schema: SchemaBranch
    ) -> MainSchemaTypes | None:
        """Return the previous schema of the path kind, found by ID so that a kind renamed in the same load is found."""
        if new_schema.has(name=schema_path.schema_kind):
            new_node_schema = new_schema.get(name=schema_path.schema_kind, duplicate=False)
            if new_node_schema.id:
                try:
                    return previous_schema.get_by_id(id=new_node_schema.id, duplicate=False)
                except SchemaNotFoundError:
                    pass
        if previous_schema.has(name=schema_path.schema_kind):
            return previous_schema.get(name=schema_path.schema_kind, duplicate=False)
        return None

    async def execute_pre_queries(
        self,
        migration_input: MigrationInput,  # noqa: ARG002
        result: MigrationResult,
        branch: Branch,  # noqa: ARG002
    ) -> MigrationResult:
        return result

    async def execute_post_queries(
        self,
        migration_input: MigrationInput,  # noqa: ARG002
        result: MigrationResult,
        branch: Branch,  # noqa: ARG002
    ) -> MigrationResult:
        return result

    async def build_query(
        self,
        migration_query: type[MigrationBaseQuery],
        migration_input: MigrationInput,
        branch: Branch,
    ) -> MigrationBaseQuery:
        """Build one query of the migration; a migration whose query text depends on a read runs that read here."""
        return await migration_query.init(
            db=migration_input.db,
            branch=branch,
            at=migration_input.at,
            migration=self,
            user_id=migration_input.user_id,
            operation_ats=migration_input.operation_ats,
            node_ids=migration_input.node_ids,
        )

    def get_queries_to_run(
        self,
        migration_input: MigrationInput,  # noqa: ARG002
    ) -> Sequence[type[MigrationBaseQuery]]:
        """Return the queries that the migration runs for this input, or none when it has nothing to change."""
        return self.queries

    async def build_queries(self, migration_input: MigrationInput, branch: Branch) -> list[MigrationBaseQuery]:
        """Build every query that the migration runs for this input, in the order it runs them."""
        return [
            await self.build_query(migration_query=migration_query, migration_input=migration_input, branch=branch)
            for migration_query in self.get_queries_to_run(migration_input=migration_input)
        ]

    async def count_changes(self, migration_input: MigrationInput, branch: Branch) -> tuple[MigrationKindCount, ...]:
        """Return, per kind, the nodes that the migration would change and the items it would delete, without a write.

        The deleted items are the nodes for a node removal, else their values or peers. A kind that several queries
        select gets the highest node count of them, because they select the same nodes, and the sum of their deleted
        counts, because each query deletes other items. The counts hold for a migration that runs on the data as it
        is: a migration that selects nodes by a kind or a name that an earlier migration of the same schema change
        writes is counted before that write. The entries are ordered by kind, and a kind with no node to change has no
        entry.
        """
        node_counts: dict[str, int] = {}
        deleted_counts: dict[str, int] = {}
        for query in await self.build_queries(migration_input=migration_input, branch=branch):
            for kind_count in await query.count_changes(db=migration_input.db):
                node_counts[kind_count.kind] = max(node_counts.get(kind_count.kind, 0), kind_count.node_count)
                deleted_counts[kind_count.kind] = deleted_counts.get(kind_count.kind, 0) + kind_count.deleted_count
        return tuple(
            MigrationKindCount(kind=kind, node_count=node_counts[kind], deleted_count=deleted_counts[kind])
            for kind in sorted(node_counts)
            if node_counts[kind] > 0
        )

    async def execute_queries(
        self,
        migration_input: MigrationInput,
        result: MigrationResult,
        branch: Branch,
        queries: Sequence[type[MigrationBaseQuery]],
    ) -> MigrationResult:
        for migration_query in queries:
            try:
                query = await self.build_query(
                    migration_query=migration_query, migration_input=migration_input, branch=branch
                )
                await query.execute(db=migration_input.db)
                result.nbr_migrations_executed += query.get_nbr_migrations_executed()
            # Per-query failures become result errors so the runner reports them instead of crashing
            except Exception as exc:
                if _should_propagate(db=migration_input.db, exc=exc):
                    raise
                result.errors.append(str(exc))
                return result

        return result

    @retry_db_transaction(name="schema_migration")
    async def execute(
        self,
        migration_input: MigrationInput,
        branch: Branch,
        queries: Sequence[type[MigrationBaseQuery]] | None = None,
    ) -> MigrationResult:
        async with migration_input.db.start_transaction() as ts:
            result = MigrationResult()
            txn_migration_input = dataclasses.replace(migration_input, db=ts)

            await self.execute_pre_queries(migration_input=txn_migration_input, result=result, branch=branch)
            queries_to_execute = queries or self.queries
            await self.execute_queries(
                migration_input=txn_migration_input, result=result, branch=branch, queries=queries_to_execute
            )
            await self.execute_post_queries(migration_input=txn_migration_input, result=result, branch=branch)

        return result

    @property
    def new_schema(self) -> MainSchemaTypes:
        if self.new_node_schema:
            return self.new_node_schema
        raise ValueError("new_node_schema hasn't been initialized")

    @property
    def previous_schema(self) -> MainSchemaTypes:
        if self.previous_node_schema:
            return self.previous_node_schema
        raise ValueError("previous_node_schema hasn't been initialized")


class AttributeSchemaMigration(SchemaMigration):
    @property
    def new_attribute_schema(self) -> AttributeSchema:
        if not self.schema_path.field_name:
            raise ValueError("field_name is not defined")
        return self.new_schema.get_attribute(name=self.schema_path.field_name)

    @property
    def previous_attribute_schema(self) -> AttributeSchema:
        if not self.schema_path.field_name:
            raise ValueError("field_name is not defined")
        return self.previous_schema.get_attribute(name=self.schema_path.field_name)

    @property
    def previous_version_of_new_attribute_schema(self) -> AttributeSchema | None:
        """Return the previous version of the attribute in the path, found by ID so that a rename in the same load is found."""
        return find_previous_attribute_schema(previous_schema=self.previous_schema, attribute=self.new_attribute_schema)


class RelationshipSchemaMigration(SchemaMigration):
    @property
    def new_relationship_schema(self) -> RelationshipSchema:
        if not self.schema_path.field_name:
            raise ValueError("field_name is not defined")
        return self.new_schema.get_relationship(name=self.schema_path.field_name)

    @property
    def previous_relationship_schema(self) -> RelationshipSchema:
        if not self.schema_path.field_name or not self.previous_node_schema:
            raise ValueError("field_name is not defined")
        return self.previous_schema.get_relationship(name=self.schema_path.field_name)


class GraphMigration(BaseMigration):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    queries: Sequence[type[Query]] = Field(..., description="List of queries to execute for this migration")

    @retry_db_transaction(name="graph_migration")
    async def execute(self, migration_input: MigrationInput) -> MigrationResult:
        async with migration_input.db.start_transaction() as ts:
            txn_migration_input = MigrationInput(db=ts, at=migration_input.at, console=migration_input.console)
            return await self.do_execute(migration_input=txn_migration_input)

    async def do_execute(self, migration_input: MigrationInput) -> MigrationResult:
        result = MigrationResult()
        for migration_query in self.queries:
            try:
                query = await migration_query.init(db=migration_input.db, at=migration_input.at)
                await query.execute(db=migration_input.db)
            # Per-query failures become result errors so the runner reports them instead of crashing
            except Exception as exc:
                if _should_propagate(db=migration_input.db, exc=exc):
                    raise
                result.errors.append(str(exc))
                return result

        return result


class InternalSchemaMigration(BaseMigration):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    migrations: Sequence[SchemaMigration] = Field(..., description="")

    async def execute(self, migration_input: MigrationInput) -> MigrationResult:
        result = MigrationResult()

        default_branch = registry.get_branch_from_registry()

        for migration in self.migrations:
            try:
                execution_result = await migration.execute(migration_input=migration_input, branch=default_branch)
                result.errors.extend(execution_result.errors)
            # First failing sub-migration is recorded as a result error and aborts the remaining steps
            except Exception as exc:  # noqa: BLE001
                result.errors.append(str(exc))
                return result

        return result


class ArbitraryMigration(BaseMigration):
    async def execute(self, migration_input: MigrationInput) -> MigrationResult:
        raise NotImplementedError()


class MigrationRequiringRebase(BaseMigration):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    async def execute_against_branch(self, migration_input: MigrationInput, branch: Branch) -> MigrationResult:
        """Method that will be run against non-default branches, it assumes that the branches have been rebased."""
        raise NotImplementedError()

    async def execute(self, migration_input: MigrationInput) -> MigrationResult:
        """Method that will be run against the default branch."""
        raise NotImplementedError()
