from __future__ import annotations

import asyncio
import functools
import random
import time
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Self, TypeVar

from neo4j import (
    READ_ACCESS,
    WRITE_ACCESS,
    Address,
    AsyncDriver,
    AsyncGraphDatabase,
    AsyncResult,
    AsyncSession,
    AsyncTransaction,
    NotificationDisabledClassification,
    NotificationMinimumSeverity,
    Query,
    Record,
    TrustAll,
    TrustCustomCAs,
    TrustSystemCAs,
)
from neo4j.exceptions import ClientError, Neo4jError, ServiceUnavailable, SessionExpired, TransientError
from opentelemetry import trace

from infrahub import config, lock
from infrahub.constants.database import DatabaseType, Neo4jRuntime
from infrahub.core import registry
from infrahub.core.constants import (
    GLOBAL_BRANCH_NAME,
)
from infrahub.core.query import QueryType
from infrahub.core.schema import GenericSchema, NodeSchema
from infrahub.exceptions import DatabaseError, QueryTimeoutError
from infrahub.execution_priority import get_execution_priority
from infrahub.log import get_logger
from infrahub.utils import InfrahubStringEnum

from .connection_metrics import instrument_connection_pool
from .dialect import get_database_dialect
from .load_signal_registry import get_reference_query_load_tracker
from .metrics import (
    CONNECTION_POOL_USAGE,
    CONNECTION_WAIT_METRICS,
    QUERY_EXECUTION_METRICS,
    REFERENCE_QUERY_NAME,
    TRANSACTION_RETRIES,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable, Coroutine
    from types import TracebackType

    # neo4j only exports the concrete trust stores, not the base class the driver accepts.
    from neo4j._conf import TrustStore

    from infrahub.core.branch import Branch
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database.dialect import DatabaseDialect
    from infrahub.workflows.constants import WorkflowPriority

validated_database: dict[str, bool] = {}
R = TypeVar("R")

# The server timings that Neo4j returns, in whole milliseconds, in the metadata of each result.
NEO4J_TIMING_SPAN_ATTRIBUTES: tuple[tuple[str, str], ...] = (
    ("t_first", "neo4j.result_available_after_ms"),
    ("t_last", "neo4j.result_consumed_after_ms"),
)

log = get_logger()


@dataclass
class QueryConfig:
    neo4j_runtime: Neo4jRuntime = Neo4jRuntime.DEFAULT
    profile_memory: bool = False


class InfrahubDatabaseMode(InfrahubStringEnum):
    DRIVER = "driver"
    SESSION = "session"
    TRANSACTION = "transaction"


class InfrahubDatabaseSessionMode(InfrahubStringEnum):
    READ = "read"
    WRITE = "write"


def get_branch_name(branch: Branch | str | None = None) -> str:
    if not branch:
        return registry.default_branch
    if isinstance(branch, str):
        return branch

    return branch.name


class DatabaseSchemaManager:
    def __init__(self, db: InfrahubDatabase) -> None:
        self._db = db

    def get(
        self, name: str, branch: Branch | str | None = None, duplicate: bool = True, check_branch_only: bool = False
    ) -> MainSchemaTypes:
        branch_name = get_branch_name(branch=branch)
        if branch_name not in self._db._schemas:
            return registry.schema.get(
                name=name, branch=branch, duplicate=duplicate, check_branch_only=check_branch_only
            )
        return self._db._schemas[branch_name].get(name=name, duplicate=duplicate)

    def get_node_schema(self, name: str, branch: Branch | str | None = None, duplicate: bool = True) -> NodeSchema:
        schema = self.get(name=name, branch=branch, duplicate=duplicate)
        if isinstance(schema, NodeSchema):
            return schema

        raise ValueError("The selected node is not of type NodeSchema")

    def get_generic_schema(
        self, name: str, branch: Branch | str | None = None, duplicate: bool = True
    ) -> GenericSchema:
        schema = self.get(name=name, branch=branch, duplicate=duplicate)
        if isinstance(schema, GenericSchema):
            return schema

        raise ValueError("The selected node is not of type GenericSchema")

    def set(self, name: str, schema: MainSchemaTypes, branch: str | None = None) -> None:
        branch_name = get_branch_name(branch=branch)
        if branch_name not in self._db._schemas:
            registry.schema.set(name=name, schema=schema, branch=branch)
            return
        self._db._schemas[branch_name].set(name=name, schema=schema)

    def has(self, name: str, branch: Branch | str | None = None) -> bool:
        branch_name = get_branch_name(branch=branch)
        if branch_name not in self._db._schemas:
            return registry.schema.has(name=name, branch=branch)
        return self._db._schemas[branch_name].has(name=name)

    def get_full(self, branch: Branch | str | None = None, duplicate: bool = True) -> dict[str, MainSchemaTypes]:
        branch_name = get_branch_name(branch=branch)
        if branch_name not in self._db._schemas:
            return registry.schema.get_full(branch=branch)
        return self._db._schemas[branch_name].get_all(duplicate=duplicate)

    async def get_full_safe(
        self, branch: Branch | str | None = None, duplicate: bool = True
    ) -> dict[str, MainSchemaTypes]:
        await lock.registry.local_schema_wait()
        return self.get_full(branch=branch, duplicate=duplicate)

    def get_schema_branch(self, name: str) -> SchemaBranch:
        """Return a schema branch object based on its name.

        If the branch is the global one, the default branch will be returned.
        """
        branch_name = registry.default_branch if name == GLOBAL_BRANCH_NAME else name
        if branch_name not in self._db._schemas:
            return registry.schema.get_schema_branch(name=branch_name)
        return self._db._schemas[branch_name]


class InfrahubDatabase:
    """Base class for database access."""

    def __init__(
        self,
        driver: AsyncDriver,
        mode: InfrahubDatabaseMode = InfrahubDatabaseMode.DRIVER,
        db_type: DatabaseType | None = None,
        default_neo4j_runtime: Neo4jRuntime = Neo4jRuntime.DEFAULT,
        schemas: list[SchemaBranch] | None = None,
        session: AsyncSession | None = None,
        session_access_mode: str | None = None,
        session_mode: InfrahubDatabaseSessionMode = InfrahubDatabaseSessionMode.WRITE,
        transaction: AsyncTransaction | None = None,
        queries_names_to_config: dict[str, QueryConfig] | None = None,
        writer_read_priorities: frozenset[WorkflowPriority] = frozenset(),
        dialect: DatabaseDialect | None = None,
    ) -> None:
        self._mode: InfrahubDatabaseMode = mode
        self._driver: AsyncDriver = driver
        self._writer_read_priorities = writer_read_priorities
        self._session: AsyncSession | None = session
        self._session_access_mode: str | None = session_access_mode
        self._session_mode: InfrahubDatabaseSessionMode = session_mode
        self._is_session_local: bool = False
        self._transaction: AsyncTransaction | None = transaction
        self._transaction_holds: AsyncExitStack | None = None
        self._transaction_task: asyncio.Task[Any] | None = None
        self.default_neo4j_runtime = default_neo4j_runtime
        self.queries_names_to_config = queries_names_to_config if queries_names_to_config is not None else {}

        if schemas:
            self._schemas: dict[str, SchemaBranch] = {schema.name: schema for schema in schemas}
        else:
            self._schemas = {}
        self.schema: DatabaseSchemaManager = DatabaseSchemaManager(db=self)

        if db_type and isinstance(db_type, DatabaseType):
            self.db_type = db_type
        else:
            self.db_type = config.SETTINGS.database.db_type
        self.dialect = dialect if dialect is not None else get_database_dialect(self.db_type)

    @property
    def is_session(self) -> bool:
        if self._mode == InfrahubDatabaseMode.SESSION:
            return True
        return False

    @property
    def is_transaction(self) -> bool:
        if self._mode == InfrahubDatabaseMode.TRANSACTION:
            return True
        return False

    def get_context(self) -> dict[str, Any]:
        """This method is meant to be overridden by subclasses in order to fill in subclass attributes.

        to methods returning a copy of this object using self.__class__ constructor.

        """
        return {}

    def add_schema(self, schema: SchemaBranch, name: str | None = None) -> None:
        self._schemas[name or schema.name] = schema

    def purge_inactive_schemas(self, active_branches: list[str]) -> list[str]:
        """Return non active schema branches that were purged."""
        removed_branches: list[str] = []
        for branch_name in list(self._schemas.keys()):
            if branch_name not in active_branches:
                del self._schemas[branch_name]
                removed_branches.append(branch_name)

        return removed_branches

    def start_session(self, read_only: bool = False, schemas: list[SchemaBranch] | None = None) -> InfrahubDatabase:
        """Create a new InfrahubDatabase object in Session mode."""
        session_mode = InfrahubDatabaseSessionMode.WRITE
        if read_only:
            session_mode = InfrahubDatabaseSessionMode.READ

        context = self.get_context()

        return self.__class__(
            mode=InfrahubDatabaseMode.SESSION,
            db_type=self.db_type,
            default_neo4j_runtime=self.default_neo4j_runtime,
            schemas=schemas or list(self._schemas.values()),
            driver=self._driver,
            session_mode=session_mode,
            queries_names_to_config=self.queries_names_to_config,
            writer_read_priorities=self._writer_read_priorities,
            dialect=self.dialect,
            **context,
        )

    def start_transaction(self, schemas: list[SchemaBranch] | None = None) -> InfrahubDatabase:
        context = self.get_context()

        return self.__class__(
            mode=InfrahubDatabaseMode.TRANSACTION,
            db_type=self.db_type,
            default_neo4j_runtime=self.default_neo4j_runtime,
            schemas=schemas or list(self._schemas.values()),
            driver=self._driver,
            session=self._session,
            session_access_mode=self._session_access_mode,
            session_mode=self._session_mode,
            queries_names_to_config=self.queries_names_to_config,
            writer_read_priorities=self._writer_read_priorities,
            dialect=self.dialect,
            **context,
        )

    def _access_mode(self) -> str:
        # A cluster runs a write-mode session on its leader, which is where writer-read priorities must read.
        if (
            self._session_mode == InfrahubDatabaseSessionMode.READ
            and get_execution_priority() not in self._writer_read_priorities
        ):
            return READ_ACCESS
        return WRITE_ACCESS

    def _reads_on_writer(self) -> bool:
        """Whether this is a read-only session whose open session runs on the writer."""
        return self._session_mode == InfrahubDatabaseSessionMode.READ and self._session_access_mode == WRITE_ACCESS

    def _open_session(self, access_mode: str) -> AsyncSession:
        self._session = self._driver.session(
            database=config.SETTINGS.database.database_name, default_access_mode=access_mode
        )
        self._session_access_mode = access_mode
        return self._session

    async def _reopen_session_on_reader(self) -> None:
        await self._get_open_session().close()
        self._open_session(access_mode=READ_ACCESS)

    async def session(self) -> AsyncSession:
        if self._session:
            return self._session

        self._is_session_local = True
        return self._open_session(access_mode=self._access_mode())

    async def transaction(self, name: str | None) -> AsyncTransaction:
        if self._transaction:
            return self._transaction

        session = await self.session()
        self._transaction = await session.begin_transaction(
            metadata={"name": name, "infrahub_id": f"{trace.get_current_span().get_span_context().span_id:x}"}
        )
        return self._transaction

    async def __aenter__(self) -> Self:
        if self._mode == InfrahubDatabaseMode.SESSION:
            self._open_session(access_mode=self._access_mode())

        elif self._mode == InfrahubDatabaseMode.TRANSACTION:
            session = await self.session()
            self._transaction = await session.begin_transaction()
            self._transaction_holds = AsyncExitStack()
            self._transaction_task = asyncio.current_task()

        return self

    @property
    def can_hold_until_transaction_end(self) -> bool:
        """Whether a transaction is open on this object; only the task that opened it can hold a context."""
        return self._transaction_holds is not None

    async def hold_until_transaction_end(self, context: AbstractAsyncContextManager[object]) -> None:
        """Enter `context` and exit it once the transaction commits or rolls back.

        Raises:
            RuntimeError: When no transaction was opened on this object with `async with`, or when a task other
                than the one that opened the transaction calls it.

        """
        if self._transaction_holds is None:
            raise RuntimeError("No database transaction is open to hold the context until it ends")
        # Locks record their holder per task, so a context entered by another task cannot be exited at the end.
        if asyncio.current_task() is not self._transaction_task:
            raise RuntimeError("Only the task that opened the database transaction can hold a context until it ends")
        await self._transaction_holds.enter_async_context(context)

    def _get_open_session(self) -> AsyncSession:
        if self._session is None:
            raise RuntimeError("No database session is currently open")
        return self._session

    def _get_open_transaction(self) -> AsyncTransaction:
        if self._transaction is None:
            raise RuntimeError("No database transaction is currently open")
        return self._transaction

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._mode == InfrahubDatabaseMode.SESSION:
            await self._get_open_session().close()
            return

        if self._mode == InfrahubDatabaseMode.TRANSACTION:
            transaction = self._get_open_transaction()
            try:
                if exc_type is not None:
                    await transaction.rollback()
                else:
                    try:
                        await transaction.commit()
                    except Neo4jError as exc:
                        raise exc
                    finally:
                        await transaction.close()
            finally:
                try:
                    await self._release_transaction_holds()
                finally:
                    if self._is_session_local:
                        await self._get_open_session().close()

    async def _release_transaction_holds(self) -> None:
        """Exit every context held until the transaction ended; raises nothing but cancellation."""
        holds, self._transaction_holds = self._transaction_holds, None
        self._transaction_task = None
        if holds is None:
            return
        try:
            await holds.aclose()
        # Cleanup after the commit or rollback, whose outcome a failed release must not replace.
        except Exception:
            log.exception("Failed to release a context held until the end of the transaction")

    async def close(self) -> None:
        await self._driver.close()

    async def execute_query(
        self,
        query: str,
        params: dict[str, Any] | None = None,
        name: str = "undefined",
        context: dict[str, str] | None = None,
        type: QueryType | None = None,
        timeout_seconds: float | None = None,
    ) -> list[Record]:
        results, _ = await self.execute_query_with_metadata(
            query=query, params=params, name=name, context=context, type=type, timeout_seconds=timeout_seconds
        )
        return results

    async def execute_query_with_metadata(
        self,
        query: str,
        params: dict[str, Any] | None = None,
        name: str = "undefined",
        context: dict[str, str] | None = None,
        type: QueryType | None = None,
        timeout_seconds: float | None = None,
    ) -> tuple[list[Record], dict[str, Any]]:
        connpool_usage = self._driver._pool.in_use_connection_count(self._driver._pool.address)
        CONNECTION_POOL_USAGE.labels(self._driver._pool.address).set(float(connpool_usage))

        if config.SETTINGS.database.max_concurrent_queries:
            while connpool_usage > config.SETTINGS.database.max_concurrent_queries:
                await asyncio.sleep(config.SETTINGS.database.max_concurrent_queries_delay)
                connpool_usage = self._driver._pool.in_use_connection_count(self._driver._pool.address)

        with trace.get_tracer(__name__).start_as_current_span("execute_db_query_with_metadata") as span:
            span.set_attribute("query", query)
            if name:
                span.set_attribute("query_name", name)

            runtime = self.default_neo4j_runtime

            if self.db_type == DatabaseType.MEMGRAPH:
                # Memgraph does not parse Neo4j planner hints
                query = self.dialect.adapt_index_hints(query)

            if self.db_type == DatabaseType.NEO4J:
                query_config = self.queries_names_to_config.get(name, None)

                if query_config and query_config.neo4j_runtime not in {Neo4jRuntime.DEFAULT, Neo4jRuntime.UNDEFINED}:
                    runtime = query_config.neo4j_runtime

                if (
                    type
                    and type == QueryType.READ
                    and runtime not in {Neo4jRuntime.DEFAULT, Neo4jRuntime.UNDEFINED}
                    and not (self.is_transaction and runtime == Neo4jRuntime.PARALLEL)
                ):
                    query = f"CYPHER runtime = {runtime.value}\n" + query
                else:
                    runtime = Neo4jRuntime.DEFAULT

                if query_config and query_config.profile_memory:
                    query = "PROFILE\n" + query

            labels = {
                "type": type.value if type else self._session_mode.value,
                "query": name,
                "runtime": runtime.value,
                "context1": "",
                "context2": "",
            }
            if context:
                labels.update(
                    {
                        f"context{idx + 1}": f"{key}__{value}"
                        for idx, (key, value) in enumerate(context.items())
                        if idx <= 1
                    }
                )

            with QUERY_EXECUTION_METRICS.labels(**labels).time():
                execution_start = time.monotonic()
                try:
                    response, results = await self._run_and_fetch(
                        query=query, params=params, name=name, timeout_seconds=timeout_seconds
                    )
                    if response is None:
                        span.set_attribute("rows", "empty")
                        return [], {}
                except ClientError as exc:
                    # A server-side transaction timeout surfaces as a ClientError while the
                    # result is consumed; translate it into a domain error callers can handle.
                    if exc.code and "TransactionTimedOut" in exc.code:
                        raise QueryTimeoutError(
                            message=f"Query '{name}' exceeded its execution time budget of {timeout_seconds}s"
                        ) from exc
                    raise
                # Time the query ourselves (submission through row drain). Only READ executions of
                # the reference query feed the database-stress signal, so a write sharing the name
                # cannot pollute the floor or the window, and neither can a read that its priority
                # moved from a cluster's readers to its leader.
                if name == REFERENCE_QUERY_NAME and type == QueryType.READ and not self._reads_on_writer():
                    get_reference_query_load_tracker().record(time.monotonic() - execution_start)
                metadata = response._metadata or {}
                span.set_attribute("rows", len(results))
                if span.is_recording():
                    for metadata_key, attribute in NEO4J_TIMING_SPAN_ATTRIBUTES:
                        timing = metadata.get(metadata_key)
                        if isinstance(timing, int):
                            span.set_attribute(attribute, timing)
                return results, metadata

    async def _run_and_fetch(
        self, query: str, params: dict[str, Any] | None, name: str, timeout_seconds: float | None
    ) -> tuple[AsyncResult | None, list[Record]]:
        """Run the query and read all its rows; a read moved to the writer runs again on a reader if its session expires.

        Raises:
            SessionExpired: If the session expires outside of a read moved to the writer, or again on the reader.

        """
        try:
            return await self._run_and_fetch_once(
                query=query, params=params, name=name, timeout_seconds=timeout_seconds
            )
        except SessionExpired:
            # A cluster has no writer during a leader election, while its followers still serve reads.
            if self.is_transaction or not self._reads_on_writer():
                raise
            log.warning("No database writer is available, running the read on a reader", query=name)
            await self._reopen_session_on_reader()
            return await self._run_and_fetch_once(
                query=query, params=params, name=name, timeout_seconds=timeout_seconds
            )

    async def _run_and_fetch_once(
        self, query: str, params: dict[str, Any] | None, name: str, timeout_seconds: float | None
    ) -> tuple[AsyncResult | None, list[Record]]:
        response = await self.run_query(query=query, params=params, name=name, timeout_seconds=timeout_seconds)
        if response is None:
            return None, []
        return response, [item async for item in response]

    async def run_query(
        self,
        query: str,
        params: dict[str, Any] | None = None,
        name: str | None = "undefined",
        timeout_seconds: float | None = None,
    ) -> AsyncResult:
        if self.is_transaction:
            # An explicit transaction's timeout is fixed at begin_transaction time, so a
            # per-query timeout cannot be applied here; auto-commit queries carry it on the
            # Query wrapper below.
            transaction = await self.transaction(name=name)
            try:
                return await transaction.run(query=query, parameters=params)
            except ServiceUnavailable as exc:
                log.error("Database Service unavailable", error=str(exc))
                raise DatabaseError(message="Unable to connect to the database") from exc

        session = await self.session()
        auto_commit_query = Query(
            text=query,
            metadata={"name": name, "infrahub_id": f"{trace.get_current_span().get_span_context().span_id:x}"},
            timeout=timeout_seconds,
        )
        try:
            return await session.run(query=auto_commit_query, parameters=params)
        except ServiceUnavailable as exc:
            log.error("Database Service unavailable", error=str(exc))
            raise DatabaseError(message="Unable to connect to the database") from exc

    def render_list_comprehension(self, items: str, item_name: str) -> str:
        if self.db_type == DatabaseType.MEMGRAPH:
            return f"extract(i in {items} | i.{item_name})"
        return f"[i IN {items} | i.{item_name}]"

    def render_list_comprehension_with_list(self, items: str, item_names: list[str]) -> str:
        item_names_str = ",".join([f"i.{name}" for name in item_names])
        if self.db_type == DatabaseType.MEMGRAPH:
            return f"extract(i in {items} | [{item_names_str}])"
        return f"[i IN {items} | [{item_names_str}]]"

    def render_uuid_generation(self, node_label: str, node_attr: str, index: int = 1) -> str:
        generate_uuid_query = f"SET {node_label}.{node_attr} = randomUUID()"
        if self.db_type == DatabaseType.MEMGRAPH:
            generate_uuid_query = f"""
            CALL uuid_generator.get() YIELD uuid AS uuid{index}
            SET {node_label}.{node_attr} = uuid{index}
            """
        return generate_uuid_query

    def get_id_function_name(self) -> str:
        if self.db_type == DatabaseType.NEO4J:
            return "elementId"
        return "ID"

    def to_database_id(self, db_id: str | int) -> str | int:
        if self.db_type == DatabaseType.NEO4J:
            return db_id
        try:
            return int(db_id)
        except ValueError:
            return db_id


async def create_database(driver: AsyncDriver, database_name: str) -> None:
    default_db = driver.session()
    # Backtick-quote so dashes and dots in the name are not parsed as Cypher operators.
    escaped_name = database_name.replace("`", "``")
    await default_db.run(f"CREATE DATABASE `{escaped_name}` WAIT")


async def validate_database(
    driver: AsyncDriver, database_name: str, retry: int = 0, retry_interval: int = 1, create_db: bool = True
) -> bool:
    """Validate if a database is present in Neo4j by executing a simple query.

    Args:
        driver (AsyncDriver): Neo4j Driver
        database_name (str): Name of the database in Neo4j
        retry (int, optional): Number of retry before raising an exception. Defaults to 0.
        retry_interval (int, optional): Time between retries in second. Defaults to 1.

    Raises:
        ClientError: When the database query fails and retries are exhausted.

    """
    try:
        session = driver.session(database=database_name)
        await session.run("SHOW TRANSACTIONS")
        validated_database[database_name] = True

    except ClientError as exc:
        if create_db and exc.code == "Neo.ClientError.Database.DatabaseNotFound":
            await create_database(driver=driver, database_name=config.SETTINGS.database.database_name)

        if retry == 0:
            raise

        await asyncio.sleep(retry_interval)
        await validate_database(driver=driver, database_name=database_name, retry=retry - 1, create_db=False)

    return True


def build_address_resolver(members: list[str], default_port: int) -> Callable[[Address], list[Address]]:
    """Build a driver address resolver that expands the initial address into all configured cluster members.

    The driver tries the returned addresses in order, providing failover for the initial
    connection when one of the members is unreachable. The driver invokes the resolver for
    every connection it opens, including ones targeting specific servers discovered through
    a routing table, so any address other than the initial one is passed through unchanged.
    """
    addresses = [Address.parse(member, default_port=default_port) for member in members]
    initial_address = addresses[0]

    def resolver(address: Address) -> list[Address]:
        if (address.host, address.port) == (initial_address.host, initial_address.port):
            return addresses
        return [address]

    return resolver


async def get_db(retry: int = 0) -> AsyncDriver:
    trusted_certificates: TrustStore = TrustSystemCAs()
    if config.SETTINGS.database.tls_insecure:
        trusted_certificates = TrustAll()
    elif config.SETTINGS.database.tls_ca_file:
        trusted_certificates = TrustCustomCAs(config.SETTINGS.database.tls_ca_file)

    address_resolver = None
    members = config.SETTINGS.database.address_members
    if len(members) > 1:
        if config.SETTINGS.database.protocol == "bolt":
            log.warning(
                "Multiple database members are configured with the 'bolt' protocol: "
                "the driver will pin all traffic to the first reachable member, without "
                "routing awareness. The 'neo4j' protocol is recommended for clusters.",
                members=members,
            )
        address_resolver = build_address_resolver(members=members, default_port=config.SETTINGS.database.port)

    pool_connection_kwargs: dict[str, int] = {}
    if config.SETTINGS.database.max_connection_lifetime is not None:
        pool_connection_kwargs["max_connection_lifetime"] = config.SETTINGS.database.max_connection_lifetime
    if config.SETTINGS.database.liveness_check_timeout is not None:
        pool_connection_kwargs["liveness_check_timeout"] = config.SETTINGS.database.liveness_check_timeout

    driver = AsyncGraphDatabase.driver(
        config.SETTINGS.database.database_uri,
        auth=(config.SETTINGS.database.username, config.SETTINGS.database.password),
        encrypted=config.SETTINGS.database.tls_enabled,
        trusted_certificates=trusted_certificates,
        resolver=address_resolver,
        notifications_disabled_classifications=[
            NotificationDisabledClassification.UNRECOGNIZED,
            # Suppress spurious warnings for optional relationship types not yet in DB schema (HAS_OWNER, HAS_SOURCE, etc.)
            NotificationDisabledClassification.SCHEMA,
        ],
        notifications_min_severity=NotificationMinimumSeverity.WARNING,
        max_connection_pool_size=config.SETTINGS.database.max_connection_pool_size,
        **pool_connection_kwargs,
    )
    instrument_connection_pool(
        driver=driver,
        pool_size=config.SETTINGS.database.max_connection_pool_size,
        record_wait=CONNECTION_WAIT_METRICS.observe,
    )

    if config.SETTINGS.database.database_name not in validated_database:
        await validate_database(
            driver=driver, database_name=config.SETTINGS.database.database_name, retry=retry, create_db=True
        )

    return driver


def is_retriable_db_error(exc: BaseException) -> bool:
    """Whether a database error can be replayed on a fresh transaction rather than failed."""
    if isinstance(exc, TransientError):
        return True
    if isinstance(exc, ClientError):
        return exc.code == "Neo.ClientError.Statement.EntityNotFound"
    return False


@asynccontextmanager
async def within_transaction(db: InfrahubDatabase) -> AsyncGenerator[InfrahubDatabase]:
    """Yield a database running a transaction, joining the one already open rather than nesting a second one."""
    if db.is_transaction:
        yield db
        return
    async with db.start_transaction() as dbt:
        yield dbt


def retry_db_transaction(
    name: str,
) -> Callable[[Callable[..., Coroutine[Any, Any, R]]], Callable[..., Coroutine[Any, Any, R]]]:
    def func_wrapper(func: Callable[..., Coroutine[Any, Any, R]]) -> Callable[..., Coroutine[Any, Any, R]]:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> R:
            error = Exception()
            for attempt in range(1, config.SETTINGS.database.retry_limit + 1):
                try:
                    return await func(*args, **kwargs)
                except (TransientError, ClientError) as exc:
                    if not is_retriable_db_error(exc):
                        raise
                    base_delay = config.SETTINGS.database.retry_base_delay
                    max_delay = config.SETTINGS.database.retry_max_delay
                    jitter = random.uniform(0, config.SETTINGS.database.retry_jitter_max)
                    retry_time = min(base_delay * (2 ** (attempt - 1)) + jitter, max_delay)
                    log.exception("Retry handler caught database error")
                    log.info(
                        f"Retrying database transaction, attempt {attempt}/{config.SETTINGS.database.retry_limit}",
                        retry_time=retry_time,
                    )
                    log.debug("Database transaction failed", message=exc.message)
                    TRANSACTION_RETRIES.labels(name).inc()
                    await asyncio.sleep(retry_time)
                    if attempt == config.SETTINGS.database.retry_limit:
                        error = exc
                        break
            raise error

        return wrapper

    return func_wrapper
