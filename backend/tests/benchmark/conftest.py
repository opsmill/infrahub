import asyncio
import inspect
import os
from collections.abc import Callable
from dataclasses import dataclass
from types import FunctionType, MethodType
from typing import Any

import pytest
from graphql import ExecutionResult
from infrahub_testcontainers.otel import measure
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from pytest_codspeed import BenchmarkFixture

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import BranchSupportType
from infrahub.core.initialization import (
    create_branch,
    create_default_branch,
    create_global_branch,
    create_root_node,
)
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.query import Query
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.utils import delete_all_nodes
from infrahub.database import InfrahubDatabase
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.graphql import graphql
from tests.helpers.query_plan import profile_peak_memory

NBR_WARMUP = int(os.getenv("INFRAHUB_BENCHMARK_NBR_WARMUP", "5"))


@pytest.fixture(scope="session")
def neo4j_query_planning_settings() -> dict[str, str]:
    """Neo4j's defaults, so that the benchmarks plan and run their queries as a deployment does."""
    return {}


def _span_name(func: Callable[..., Any]) -> str:
    if isinstance(func, (FunctionType, MethodType)):
        return func.__qualname__
    return type(func).__qualname__


@pytest.fixture
async def exec_async() -> Callable[..., Any]:
    def _wrapper(func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        if inspect.iscoroutinefunction(func):

            def _() -> Any:
                return asyncio.get_event_loop().run_until_complete(func(*args, **kwargs))

            return _()

        return func(*args, **kwargs)

    return _wrapper


@pytest.fixture
def span_attributes() -> dict[str, int]:
    """Attributes that the CodSpeed telemetry run adds to the span of the measured call."""
    return {}


@pytest.fixture
async def aio_benchmark(benchmark: BenchmarkFixture, span_attributes: dict[str, int]) -> Callable[..., Any]:
    def _wrapper(func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        if inspect.iscoroutinefunction(func):

            def _() -> Any:
                return asyncio.get_event_loop().run_until_complete(func(*args, **kwargs))

        else:

            def _() -> Any:
                return func(*args, **kwargs)

        # Only the CodSpeed telemetry run sets an SDK tracer provider, so the runs that measure keep the same call.
        if not isinstance(trace.get_tracer_provider(), TracerProvider):
            return benchmark(_)

        span_name = _span_name(func)

        def _traced() -> Any:
            # Inside the measured call, so the span leaves out the garbage collection that pytest-codspeed runs before it.
            with measure(span_name, **span_attributes):
                return _()

        return benchmark(_traced)

    return _wrapper


PEAK_MEMORY_ATTRIBUTE = "neo4j.peak_memory_bytes"
PEAK_MEMORY_LIMIT_PROPERTY = "neo4j.peak_memory_limit_bytes"


@pytest.fixture
def check_peak_memory(
    exec_async: Callable[..., Any],
    db: InfrahubDatabase,
    span_attributes: dict[str, int],
    record_property: Callable[[str, object], None],
) -> Callable[[Query, int], None]:
    """Fail when Neo4j needs more memory than `limit` bytes for the query, and report the memory.

    The memory is in the summary and the JUnit report of the test session, and in the CodSpeed telemetry run.

    CodSpeed measures the Python process, so it reports no change when only the memory of Neo4j grows.
    """

    def _check(query: Query, limit: int) -> None:
        peak_memory = exec_async(profile_peak_memory, db=db, query=query)
        span_attributes[PEAK_MEMORY_ATTRIBUTE] = peak_memory
        record_property(PEAK_MEMORY_ATTRIBUTE, peak_memory)
        record_property(PEAK_MEMORY_LIMIT_PROPERTY, limit)
        assert peak_memory <= limit, f"{query.name} used {peak_memory:,} bytes in Neo4j, the limit is {limit:,}"

    return _check


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """List the peak memory of each benchmark that checks it, also when the benchmark passes."""
    lines = []
    for report in [*terminalreporter.getreports("passed"), *terminalreporter.getreports("failed")]:
        properties = dict(report.user_properties)
        if report.when == "call" and PEAK_MEMORY_ATTRIBUTE in properties:
            name = report.nodeid.rsplit("::", maxsplit=1)[-1]
            memory, limit = properties[PEAK_MEMORY_ATTRIBUTE], properties[PEAK_MEMORY_LIMIT_PROPERTY]
            lines.append(f"{name}: {memory:,} bytes, limit {limit:,}")
    if lines:
        terminalreporter.section("Peak memory in Neo4j")
        for line in lines:
            terminalreporter.write_line(line)


CAR_OWNER_COUNT = 10
CARS_PER_OWNER = 30
"""A fleet of `CAR_OWNER_COUNT * CARS_PER_OWNER` cars split evenly, so that a filter on one owner is selective."""
CAR_COLORS = ("red", "blue", "green")


@dataclass
class Fleet:
    """The default branch and the cars and owners that `fleet` created on it."""

    branch: Branch
    owner_ids: list[str]
    owner_names: list[str]
    car_ids: list[str]
    car_names: list[str]

    @property
    def car_count(self) -> int:
        return len(self.car_ids)


async def reset_database(db: InfrahubDatabase) -> Branch:
    """Empty the database, create the default branch and register the internal and core schemas on it."""
    registry.delete_all()
    await delete_all_nodes(db=db)
    await create_root_node(db=db)
    branch = await create_default_branch(db=db)
    await create_global_branch(db=db)
    registry.schema = SchemaManager()

    schema_branch = registry.schema.get_schema_branch(name=branch.name)
    schema_branch.load_schema(schema=SchemaRoot(**internal_schema))
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    return branch


@pytest.fixture(scope="module")
async def fleet(db: InfrahubDatabase) -> Fleet:
    """Create the cars and their owners once for the module, so that its benchmarks measure only their operation.

    A person owns many cars and a car has one owner, and both have a human-friendly ID. The fixture
    starts from an empty database, so a module that uses it does not see the data of another module.
    """
    branch = await reset_database(db=db)
    schema_branch = registry.schema.get_schema_branch(name=branch.name)
    schema_branch.load_schema(
        schema=SchemaRoot(
            nodes=[
                {
                    "name": "Person",
                    "namespace": "Test",
                    "default_filter": "name__value",
                    "human_friendly_id": ["name__value"],
                    "branch": BranchSupportType.AWARE.value,
                    "attributes": [{"name": "name", "kind": "Text", "unique": True}],
                    "relationships": [{"name": "cars", "peer": "TestCar", "cardinality": "many"}],
                },
                {
                    "name": "Car",
                    "namespace": "Test",
                    "default_filter": "name__value",
                    "human_friendly_id": ["name__value"],
                    "branch": BranchSupportType.AWARE.value,
                    "attributes": [
                        {"name": "name", "kind": "Text", "unique": True},
                        {"name": "color", "kind": "Text", "optional": True},
                        {"name": "nbr_seats", "kind": "Number", "optional": True},
                    ],
                    "relationships": [
                        {"name": "owner", "peer": "TestPerson", "cardinality": "one"},
                        {"name": "tags", "peer": "BuiltinTag", "cardinality": "many", "optional": True},
                    ],
                },
            ]
        )
    )
    schema_branch.process()
    branch.update_schema_hash()
    await branch.save(db=db)

    data = Fleet(branch=branch, owner_ids=[], owner_names=[], car_ids=[], car_names=[])
    for owner_index in range(CAR_OWNER_COUNT):
        owner_name = f"owner-{owner_index}"
        owner = await Node.init(db=db, schema="TestPerson", branch=branch)
        await owner.new(db=db, name=owner_name)
        await owner.save(db=db)
        data.owner_ids.append(owner.id)
        data.owner_names.append(owner_name)

        for car_index in range(CARS_PER_OWNER):
            car_name = f"car-{owner_index}-{car_index}"
            car = await Node.init(db=db, schema="TestCar", branch=branch)
            await car.new(
                db=db,
                name=car_name,
                color=CAR_COLORS[car_index % len(CAR_COLORS)],
                nbr_seats=2 + car_index % 5,
                owner=owner,
            )
            await car.save(db=db)
            data.car_ids.append(car.id)
            data.car_names.append(car_name)

    return data


@pytest.fixture
def benchmark_branch(fleet: Fleet) -> Branch:
    """The branch that `run_graphql` reads from. A module with its own dataset overrides this fixture."""
    return fleet.branch


@pytest.fixture
async def run_graphql(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    benchmark_branch: Branch,
) -> Callable[..., Any]:
    """Run a GraphQL operation once to check it, warm it up, then measure it.

    The first run must return data and `expected_errors` errors, so that a benchmark whose operation is
    rejected fails instead of timing the error path. `check` receives the data of that first run.

    A GraphQL context keeps the relationships that it has read. With `new_context`, each run gets a
    context of its own, so that a benchmark of relationships reads them from the database every time.
    """

    def _run(
        source: str,
        check: Callable[[dict[str, Any]], None],
        variables: dict[str, Any] | None = None,
        new_context: bool = False,
        expected_errors: int = 0,
    ) -> None:
        benchmark_branch.update_schema_hash()
        gql_params = exec_async(prepare_graphql_params, db=db, branch=benchmark_branch)
        arguments: dict[str, Any] = {
            "schema": gql_params.schema,
            "source": source,
            "context_value": gql_params.context,
            "root_value": None,
            "variable_values": variables or {},
        }

        async def execute_in_new_context(**kwargs: Any) -> ExecutionResult:
            new_params = await prepare_graphql_params(db=db, branch=benchmark_branch)
            kwargs["context_value"] = new_params.context
            return await graphql(**kwargs)

        execute = execute_in_new_context if new_context else graphql
        result = exec_async(execute, **arguments)
        assert len(result.errors or []) == expected_errors, result.errors
        assert result.data
        check(result.data)

        for _ in range(NBR_WARMUP):
            exec_async(execute, **arguments)

        aio_benchmark(execute, **arguments)

    return _run


CHANGED_CARS = 20
NEW_CARS = 10
CHANGED_COLOR = "purple"


async def create_changed_branch(
    db: InfrahubDatabase, fleet: Fleet, branch_name: str, color: str = CHANGED_COLOR
) -> Branch:
    """Create a branch that recolors `CHANGED_CARS` cars of the default branch and adds `NEW_CARS` cars."""
    branch = await create_branch(db=db, branch_name=branch_name)
    for car_id in fleet.car_ids[:CHANGED_CARS]:
        car = await NodeManager.get_one(db=db, id=car_id, branch=branch, raise_on_error=True)
        car.get_attribute("color").value = color
        await car.save(db=db)

    for index in range(NEW_CARS):
        car = await Node.init(db=db, schema="TestCar", branch=branch)
        await car.new(db=db, name=f"{branch_name}-car-{index}", color=color, owner=fleet.owner_ids[0])
        await car.save(db=db)

    return branch
