from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from http import HTTPStatus
from time import perf_counter
from typing import TYPE_CHECKING, Any

import pytest
import yaml

from infrahub.core.registry import registry
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_DATA_CHANGE_SCAN_LIMIT
from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner
from infrahub.core.schema_change.staging.calculator import StagedImpactCalculator
from infrahub.core.schema_change.staging.data_change_counter import DATA_CHANGE_EDGE_TYPES, StagedDataChangeCounter
from infrahub.core.schema_change.staging.migration_counter import MigrationImpactCounter
from infrahub.core.schema_change.staging.operation_checker import StagedOperationChecker
from infrahub.core.timestamp import Timestamp
from infrahub.utils import get_models_dir
from tests.helpers.schema_load import store_default_branch_schema
from tests.helpers.test_app import TestInfrahubAppHoldingWorkflows

from .merge_part_timer import OTHER, CallTimer, TimedFunction, report_line
from .staged_schema_generator import (
    ADDED_ATTRIBUTE_DEFAULT_VALUE,
    ADDED_ATTRIBUTE_NAME,
    CHANGED_ATTRIBUTE_MAX_LENGTH,
    STAGED_BENCHMARK_GENERATED_KIND_COUNT,
    STAGED_BENCHMARK_NODES_PER_KIND,
    GeneratedSchema,
    create_generated_nodes,
    create_nodes,
    delete_graph,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable

    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from tests.adapters.workflow import HeldWorkflow, HoldingWorkflowExecution
    from tests.helpers.test_client import InfrahubTestClient

OPERATION_CHECK = "operation check"
PLANNING = "planning"
VALIDATIONS = "validations"
MIGRATION_COUNTS = "migration counts"
IMPACT_WRITE = "writing of the impact"

# A part with no public entry point is timed through its private method.
IMPACT_PARTS: dict[str, TimedFunction] = {
    "read of the staged change": TimedFunction(StagedImpactCalculator._read_staged),  # noqa: SLF001
    "read of the branch and its schema": TimedFunction(StagedImpactCalculator._read_branch),  # noqa: SLF001
    OPERATION_CHECK: TimedFunction(StagedOperationChecker.check),
    PLANNING: TimedFunction(StagedImpactCalculator._plan),  # noqa: SLF001
    VALIDATIONS: TimedFunction(StepValidationRunner.run),
    MIGRATION_COUNTS: TimedFunction(MigrationImpactCounter.count),
    IMPACT_WRITE: TimedFunction(StagedImpactCalculator._complete),  # noqa: SLF001
}
"""The functions that the report of a calculation times, by the name of the part that each one does, in their order."""

BASE_MODELS_FILE = "organization.yml"
BASE_GENERIC = "OrganizationGeneric"
BASE_KIND = "OrganizationManufacturer"
BASE_NODE_COUNTS = [1000, 10000]

DATA_CHANGE_KIND_COUNT = 4
DATA_CHANGE_ATTRIBUTE_COUNT = 20
DATA_CHANGE_RELATIONSHIP_COUNT = 1
DATA_CHANGE_SAMPLE_NODES = 10
DATA_CHANGE_WRITES_BELOW_THE_LIMIT = 0.5
"""The edges that the other branch writes before the first read, as a share of the scan limit."""

DATA_CHANGE_WRITES_ABOVE_THE_LIMIT = 2.2
DATA_CHANGE_SCAN_LIMIT_SHARES = (0.1, 0.25, 0.5, 1.0, 2.0)
"""The scan limits whose read is timed after every write of the other branch, as shares of the scan limit."""

DATA_CHANGE_OWN_WRITES_ABOVE_THE_LIMIT = 1.1
DATA_CHANGE_OWN_SCAN_LIMIT_SHARES = (0.1, 0.25, 0.5, 1.0)
"""The scan limits whose read is timed after the writes of the branch of the impact, as shares of the scan limit."""

IMPACT_QUERY = """
query {
  InfrahubSchemaChange(status: [STAGED]) {
    edges {
      node {
        impact {
          status
          error
          steps {
            edges {
              node {
                status
                migrations { edges { node { migration_name kind_counts { kind node_count } } } }
                validations { edges { node { constraint_name result } } }
              }
            }
          }
        }
      }
    }
  }
}
"""

DATA_CHANGES_QUERY = """
query {
  InfrahubSchemaChange(status: [STAGED]) {
    edges { node { impact { data_changes { kind count more } } } }
  }
}
"""


@dataclass(frozen=True)
class StagedScenario:
    """A schema file staged on a branch, with its calculation held."""

    title: str
    branch_name: str
    check_seconds: float
    """The time of `POST /api/schema/check` of the file on the branch, before the file was staged."""

    stage_seconds: float
    """The time of `POST /api/schema/stage` of the file, without the calculation."""

    calculation: HeldWorkflow


@dataclass(frozen=True)
class ImpactReport:
    """The duration of one calculation, of each of its parts, and of the check of the same file."""

    scenario: StagedScenario
    seconds: float
    timer: CallTimer

    def render(self) -> str:
        parts = [(name, sum(call.duration for call in self.timer.calls[name])) for name in IMPACT_PARTS]
        return "\n".join(
            [
                self.scenario.title,
                report_line(name="POST /api/schema/check of the same file", seconds=self.scenario.check_seconds),
                report_line(
                    name="POST /api/schema/stage, without the calculation", seconds=self.scenario.stage_seconds
                ),
                report_line(name="whole calculation", seconds=self.seconds),
                *(report_line(name=name, seconds=seconds, indent=4) for name, seconds in parts),
                report_line(name=OTHER, seconds=self.seconds - sum(seconds for _, seconds in parts), indent=4),
            ]
        )


def schema_request(file: dict[str, Any]) -> dict[str, Any]:
    return {"schemas": [file]}


async def load_schema_files(test_client: InfrahubTestClient, token: str, files: list[dict[str, Any]]) -> float:
    """Load the schema files on the default branch in one request, and return its duration."""
    started = perf_counter()
    response = await test_client.post("/api/schema/load", json={"schemas": files}, headers={"X-INFRAHUB-KEY": token})
    seconds = perf_counter() - started
    assert response.status_code == HTTPStatus.OK, response.text
    return seconds


async def stage_with_held_calculation(
    *,
    test_client: InfrahubTestClient,
    token: str,
    client: InfrahubClient,
    workflow: HoldingWorkflowExecution,
    branch_name: str,
    file: dict[str, Any],
    title: str,
) -> StagedScenario:
    """Create the branch, check the file on it, then stage the file and hold its calculation."""
    await client.branch.create(branch_name=branch_name, sync_with_git=False)
    headers = {"X-INFRAHUB-KEY": token}

    started = perf_counter()
    checked = await test_client.post(
        f"/api/schema/check?branch={branch_name}", json=schema_request(file), headers=headers
    )
    check_seconds = perf_counter() - started
    assert checked.status_code == HTTPStatus.ACCEPTED, checked.text

    with workflow.hold() as held:
        started = perf_counter()
        staged = await test_client.post(
            f"/api/schema/stage?branch={branch_name}", json=schema_request(file), headers=headers
        )
        stage_seconds = perf_counter() - started
    assert staged.status_code == HTTPStatus.ACCEPTED, staged.text
    [calculation] = held
    return StagedScenario(
        title=title,
        branch_name=branch_name,
        check_seconds=check_seconds,
        stage_seconds=stage_seconds,
        calculation=calculation,
    )


async def read_impact(client: InfrahubClient, branch_name: str) -> dict[str, Any]:
    result = await client.execute_graphql(query=IMPACT_QUERY, branch_name=branch_name)
    [staged] = result["InfrahubSchemaChange"]["edges"]
    return staged["node"]["impact"]


def assert_impact_counts_the_nodes(impact: dict[str, Any], extended_kind: str, nodes: int) -> None:
    """Check that the calculation ended with one passing step that would migrate every node of the extended kind."""
    assert impact["status"] == "DONE", impact["error"]
    [step] = [edge["node"] for edge in impact["steps"]["edges"]]
    assert step["status"] == "PASSES"
    assert step["validations"]["edges"]
    assert {edge["node"]["result"] for edge in step["validations"]["edges"]} == {"PASSED"}
    counts = {
        count["kind"]: count["node_count"]
        for edge in step["migrations"]["edges"]
        for count in edge["node"]["kind_counts"]
    }
    assert counts == {extended_kind: nodes}


def base_models_files() -> list[dict[str, Any]]:
    return [
        yaml.safe_load(path.read_text(encoding="utf-8"))
        for path in sorted((get_models_dir() / "base").iterdir())
        if path.suffix == ".yml"
    ]


def staged_base_models_file() -> dict[str, Any]:
    """Return the organization file with a maximum length on the description and a new attribute on the manufacturer.

    The maximum length runs a validation on the nodes of each kind of organization, and the new attribute, which has
    a default value, a migration on the manufacturers.
    """
    file = yaml.safe_load((get_models_dir() / "base" / BASE_MODELS_FILE).read_text(encoding="utf-8"))
    [generic] = [generic for generic in file["generics"] if f"{generic['namespace']}{generic['name']}" == BASE_GENERIC]
    [description] = [attribute for attribute in generic["attributes"] if attribute["name"] == "description"]
    description["max_length"] = CHANGED_ATTRIBUTE_MAX_LENGTH
    [manufacturer] = [node for node in file["nodes"] if f"{node['namespace']}{node['name']}" == BASE_KIND]
    manufacturer["attributes"] = [
        {"name": ADDED_ATTRIBUTE_NAME, "kind": "Text", "optional": True, "default_value": ADDED_ATTRIBUTE_DEFAULT_VALUE}
    ]
    return file


class StagedImpactBenchmark(TestInfrahubAppHoldingWorkflows):
    @pytest.fixture(scope="class")
    async def stored_default_branch_schema(self, db: InfrahubDatabase, initialize_registry: None) -> None:
        """Store the schema of the default branch, as an instance does when it first starts."""
        await store_default_branch_schema(db=db)

    @pytest.fixture(scope="class")
    def scenario_numbers(self) -> itertools.count[int]:
        """Number each scenario, so that each one has a branch of its own."""
        return itertools.count(start=1)

    def measure_calculation(
        self,
        *,
        prepare: Callable[[], StagedScenario],
        workflow: HoldingWorkflowExecution,
        benchmark: Any,
        exec_async: Callable[..., Any],
        capsys: pytest.CaptureFixture[str],
    ) -> list[ImpactReport]:
        """Benchmark the held calculation of each scenario that `prepare` stages, and print the report of each."""
        reports: list[ImpactReport] = []

        def setup() -> tuple[tuple[StagedScenario], dict[str, Any]]:
            return (prepare(),), {}

        def calculate(scenario: StagedScenario) -> None:
            with CallTimer(IMPACT_PARTS) as timer:
                started = perf_counter()
                exec_async(workflow.run, scenario.calculation)
                seconds = perf_counter() - started
            reports.append(ImpactReport(scenario=scenario, seconds=seconds, timer=timer))

        benchmark.pedantic(calculate, setup=setup, rounds=1, iterations=1)

        with capsys.disabled():
            for report in reports:
                print(f"\n{report.render()}")
        return reports


@pytest.mark.timeout(3600)  # Codspeed runs the setup and the calculation of each case twice.
class TestBenchmarkStagedImpactOfBaseModels(StagedImpactBenchmark):
    """Calculations of a change to the organizations of `models/base/`, at two numbers of manufacturers.

    Each calculation prints its duration, the duration of its parts and the duration of the check of the same file.
    """

    @pytest.fixture(scope="class")
    async def base_models(
        self, test_client: InfrahubTestClient, api_admin_token: str, stored_default_branch_schema: None
    ) -> None:
        await load_schema_files(test_client=test_client, token=api_admin_token, files=base_models_files())

    @pytest.fixture(scope="class")
    def created_manufacturers(self) -> list[str]:
        """The names of the manufacturers created so far, to which each case adds the ones it still needs."""
        return []

    async def prepare(
        self,
        *,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        token: str,
        workflow: HoldingWorkflowExecution,
        created: list[str],
        number: int,
        nodes: int,
    ) -> StagedScenario:
        names = [f"manufacturer-{position}" for position in range(len(created), nodes)]
        await create_nodes(
            db=db, branch_name=registry.default_branch, kind=BASE_KIND, values=[{"name": name} for name in names]
        )
        created.extend(names)
        return await stage_with_held_calculation(
            test_client=test_client,
            token=token,
            client=client,
            workflow=workflow,
            branch_name=f"bench-base-{number:03d}",
            file=staged_base_models_file(),
            title=f"Impact of a change to {BASE_MODELS_FILE} of models/base, {nodes} nodes of {BASE_KIND}",
        )

    @pytest.mark.parametrize("nodes", BASE_NODE_COUNTS)
    def test_calculation(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        workflow_local: HoldingWorkflowExecution,
        base_models: None,
        created_manufacturers: list[str],
        scenario_numbers: itertools.count[int],
        nodes: int,
        benchmark: Any,
        exec_async: Callable[..., Any],
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        def prepare() -> StagedScenario:
            return exec_async(
                self.prepare,
                db=db,
                client=client,
                test_client=test_client,
                token=api_admin_token,
                workflow=workflow_local,
                created=created_manufacturers,
                number=next(scenario_numbers),
                nodes=nodes,
            )

        reports = self.measure_calculation(
            prepare=prepare, workflow=workflow_local, benchmark=benchmark, exec_async=exec_async, capsys=capsys
        )

        for report in reports:
            impact = exec_async(read_impact, client=client, branch_name=report.scenario.branch_name)
            assert_impact_counts_the_nodes(impact=impact, extended_kind=BASE_KIND, nodes=nodes)


@dataclass(frozen=True)
class GeneratedSetup:
    load_seconds: float
    """The time of `POST /api/schema/load` of the generated schema."""

    creation_seconds: float
    """The time to create the nodes of every generated kind."""


@pytest.mark.timeout(3600)  # Codspeed runs the setup and the calculation twice.
class TestBenchmarkStagedImpactOfGeneratedSchema(StagedImpactBenchmark):
    """The calculation of a change to two kinds of a generated schema of many kinds, each with nodes.

    The calculation prints its duration, the duration of its parts and the duration of the check of the same file.
    """

    @pytest.fixture(scope="class")
    def generated_schema(self) -> GeneratedSchema:
        return GeneratedSchema()

    @pytest.fixture(scope="class")
    async def generated_nodes(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        stored_default_branch_schema: None,
        generated_schema: GeneratedSchema,
    ) -> AsyncGenerator[GeneratedSetup]:
        load_seconds = await load_schema_files(
            test_client=test_client, token=api_admin_token, files=[generated_schema.schema_file()]
        )
        started = perf_counter()
        await create_generated_nodes(db=db, branch_name=registry.default_branch, schema=generated_schema)
        yield GeneratedSetup(load_seconds=load_seconds, creation_seconds=perf_counter() - started)
        # The next test class deletes the graph in one query, which fails on a graph of this size.
        await delete_graph(db=db)

    def test_calculation(
        self,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        workflow_local: HoldingWorkflowExecution,
        generated_schema: GeneratedSchema,
        generated_nodes: GeneratedSetup,
        scenario_numbers: itertools.count[int],
        benchmark: Any,
        exec_async: Callable[..., Any],
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        def prepare() -> StagedScenario:
            return exec_async(
                stage_with_held_calculation,
                test_client=test_client,
                token=api_admin_token,
                client=client,
                workflow=workflow_local,
                branch_name=f"bench-generated-{next(scenario_numbers):03d}",
                file=generated_schema.staged_schema_file(),
                title=(
                    f"Impact of a change to two kinds of a generated schema of {STAGED_BENCHMARK_GENERATED_KIND_COUNT} "
                    f"kinds, {STAGED_BENCHMARK_NODES_PER_KIND} nodes of each kind"
                ),
            )

        reports = self.measure_calculation(
            prepare=prepare, workflow=workflow_local, benchmark=benchmark, exec_async=exec_async, capsys=capsys
        )

        with capsys.disabled():
            print(f"\nSetup of the generated schema of {generated_schema.kind_count} kinds")
            print(
                report_line(name="POST /api/schema/load of the generated schema", seconds=generated_nodes.load_seconds)
            )
            print(
                report_line(
                    name=f"creation of {STAGED_BENCHMARK_NODES_PER_KIND} nodes of each kind",
                    seconds=generated_nodes.creation_seconds,
                )
            )
        for report in reports:
            impact = exec_async(read_impact, client=client, branch_name=report.scenario.branch_name)
            assert_impact_counts_the_nodes(
                impact=impact, extended_kind=generated_schema.extended_kind, nodes=STAGED_BENCHMARK_NODES_PER_KIND
            )


@dataclass
class BranchWrites:
    """What a branch wrote after the calculation of the impact."""

    branch_name: str
    kind: str
    """The kind of the nodes that the branch creates."""

    since: Timestamp
    """A time after the calculation and before the first write."""

    nodes: int = 0
    edges_per_node: float = 0.0


async def count_changed_edges(db: InfrahubDatabase, since: Timestamp) -> int:
    """Return how many edges of the types that the count of the data changes reads started after a time."""
    edge_types = "|".join(edge_type.value for edge_type in DATA_CHANGE_EDGE_TYPES)
    query = f"""
    MATCH ()-[e:{edge_types}]->()
    WHERE e.from > $since
    RETURN count(e) AS nbr_edges
    """
    [record] = await db.execute_query(
        query=query, params={"since": since.to_string()}, name="benchmark_count_changed_edges"
    )
    return int(record["nbr_edges"])


class StagedDataChangesReadBenchmark(StagedImpactBenchmark):
    @pytest.fixture(scope="class")
    def wide_schema(self) -> GeneratedSchema:
        """A few kinds with many attributes, so that each node created writes many edges."""
        return GeneratedSchema(
            kind_count=DATA_CHANGE_KIND_COUNT,
            attribute_count=DATA_CHANGE_ATTRIBUTE_COUNT,
            relationship_count=DATA_CHANGE_RELATIONSHIP_COUNT,
        )

    @pytest.fixture(scope="class")
    async def impact_branch(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        workflow_local: HoldingWorkflowExecution,
        stored_default_branch_schema: None,
        wide_schema: GeneratedSchema,
    ) -> AsyncGenerator[str]:
        """The branch of a staged change whose impact is calculated, on a schema with a few nodes of each kind."""
        await load_schema_files(test_client=test_client, token=api_admin_token, files=[wide_schema.schema_file()])
        await create_generated_nodes(
            db=db, branch_name=registry.default_branch, schema=wide_schema, nodes_per_kind=DATA_CHANGE_SAMPLE_NODES
        )
        scenario = await stage_with_held_calculation(
            test_client=test_client,
            token=api_admin_token,
            client=client,
            workflow=workflow_local,
            branch_name="bench-data-changes",
            file=wide_schema.staged_schema_file(),
            title="Impact read after the writes of a branch",
        )
        await workflow_local.run(scenario.calculation)
        impact = await read_impact(client=client, branch_name=scenario.branch_name)
        assert_impact_counts_the_nodes(
            impact=impact, extended_kind=wide_schema.extended_kind, nodes=DATA_CHANGE_SAMPLE_NODES
        )
        yield scenario.branch_name
        # The next test class deletes the graph in one query, which fails on a graph of this size.
        await delete_graph(db=db)

    async def start_writes(
        self, db: InfrahubDatabase, schema: GeneratedSchema, branch_name: str, kind: str
    ) -> BranchWrites:
        """Write a few nodes of the kind on the branch, to measure how many edges one node writes."""
        writes = BranchWrites(branch_name=branch_name, kind=kind, since=Timestamp())
        await self.write_nodes(db=db, schema=schema, writes=writes, nodes=DATA_CHANGE_SAMPLE_NODES)
        writes.edges_per_node = await count_changed_edges(db=db, since=writes.since) / writes.nodes
        return writes

    async def write_nodes(
        self, db: InfrahubDatabase, schema: GeneratedSchema, writes: BranchWrites, nodes: int
    ) -> None:
        await create_nodes(
            db=db,
            branch_name=writes.branch_name,
            kind=writes.kind,
            values=[
                schema.node_values(f"written-{position}") for position in range(writes.nodes, writes.nodes + nodes)
            ],
        )
        writes.nodes += nodes

    async def write_up_to(
        self, db: InfrahubDatabase, schema: GeneratedSchema, writes: BranchWrites, share_of_the_limit: float
    ) -> int:
        """Write nodes on the branch until its edges are this share of the scan limit, and return their number."""
        edges = share_of_the_limit * SCHEMA_CHANGE_STAGED_DATA_CHANGE_SCAN_LIMIT
        missing_nodes = math.ceil(edges / writes.edges_per_node) - writes.nodes
        if missing_nodes > 0:
            await self.write_nodes(db=db, schema=schema, writes=writes, nodes=missing_nodes)
        return await count_changed_edges(db=db, since=writes.since)

    def measure_read(
        self, client: InfrahubClient, branch_name: str, benchmark: Any, exec_async: Callable[..., Any]
    ) -> tuple[float, list[dict[str, Any]]]:
        """Benchmark one read of the data changes of the impact, and return its duration and what it read."""
        reads: list[tuple[float, list[dict[str, Any]]]] = []

        def read() -> None:
            started = perf_counter()
            result = exec_async(client.execute_graphql, query=DATA_CHANGES_QUERY, branch_name=branch_name)
            seconds = perf_counter() - started
            [staged] = result["InfrahubSchemaChange"]["edges"]
            reads.append((seconds, staged["node"]["impact"]["data_changes"]))

        benchmark.pedantic(read, rounds=1, iterations=1)
        return reads[-1]

    def time_counts(
        self,
        *,
        db: InfrahubDatabase,
        branch_name: str,
        kinds: list[str],
        since: Timestamp,
        shares_of_the_limit: tuple[float, ...],
        exec_async: Callable[..., Any],
    ) -> list[str]:
        """Count the data changes alone with each scan limit, and return one report line for each count."""
        lines = []
        for share in shares_of_the_limit:
            scan_limit = int(share * SCHEMA_CHANGE_STAGED_DATA_CHANGE_SCAN_LIMIT)
            counter = StagedDataChangeCounter(db=db, scan_limit=scan_limit)
            started = perf_counter()
            counts = exec_async(counter.count, branch=branch_name, kinds=kinds, since=since)
            lines.append(report_line(name=f"scan limit of {scan_limit} edges", seconds=perf_counter() - started))
            assert counts.limit_reached
        return lines


@pytest.mark.timeout(3600)
class TestBenchmarkStagedDataChangesRead(StagedDataChangesReadBenchmark):
    """Reads of the data changes of an impact after another branch wrote fewer, then more edges than the scan limit.

    The tests run in the order of the file: the second read follows the writes of the first.
    """

    @pytest.fixture(scope="class")
    async def other_branch_writes(
        self, db: InfrahubDatabase, client: InfrahubClient, impact_branch: str, wide_schema: GeneratedSchema
    ) -> BranchWrites:
        """Another branch, which has written a few nodes of a kind that the staged change does not name."""
        branch = await client.branch.create(branch_name="bench-other-writes", sync_with_git=False)
        return await self.start_writes(
            db=db, schema=wide_schema, branch_name=branch.name, kind=wide_schema.kind(DATA_CHANGE_KIND_COUNT - 1)
        )

    def test_read_below_the_scan_limit(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        impact_branch: str,
        other_branch_writes: BranchWrites,
        wide_schema: GeneratedSchema,
        benchmark: Any,
        exec_async: Callable[..., Any],
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        edges = exec_async(
            self.write_up_to,
            db=db,
            schema=wide_schema,
            writes=other_branch_writes,
            share_of_the_limit=DATA_CHANGE_WRITES_BELOW_THE_LIMIT,
        )

        seconds, data_changes = self.measure_read(
            client=client, branch_name=impact_branch, benchmark=benchmark, exec_async=exec_async
        )

        with capsys.disabled():
            print(f"\nRead of data_changes, scan limit {SCHEMA_CHANGE_STAGED_DATA_CHANGE_SCAN_LIMIT} edges")
            print(report_line(name=f"after {edges} edges written by another branch (below the limit)", seconds=seconds))
        assert edges < SCHEMA_CHANGE_STAGED_DATA_CHANGE_SCAN_LIMIT
        assert data_changes == [
            {"kind": kind, "count": 0, "more": False}
            for kind in sorted([wide_schema.changed_kind, wide_schema.extended_kind])
        ]

    def test_read_above_the_scan_limit(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        impact_branch: str,
        other_branch_writes: BranchWrites,
        wide_schema: GeneratedSchema,
        benchmark: Any,
        exec_async: Callable[..., Any],
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        edges = exec_async(
            self.write_up_to,
            db=db,
            schema=wide_schema,
            writes=other_branch_writes,
            share_of_the_limit=DATA_CHANGE_WRITES_ABOVE_THE_LIMIT,
        )

        seconds, data_changes = self.measure_read(
            client=client, branch_name=impact_branch, benchmark=benchmark, exec_async=exec_async
        )

        kinds = [wide_schema.changed_kind, wide_schema.extended_kind]
        lines = [
            f"Read of data_changes, scan limit {SCHEMA_CHANGE_STAGED_DATA_CHANGE_SCAN_LIMIT} edges",
            report_line(name=f"after {edges} edges written by another branch (above the limit)", seconds=seconds),
            f"Count of the data changes after {edges} edges written by another branch, by scan limit",
            *self.time_counts(
                db=db,
                branch_name=impact_branch,
                kinds=kinds,
                since=other_branch_writes.since,
                shares_of_the_limit=DATA_CHANGE_SCAN_LIMIT_SHARES,
                exec_async=exec_async,
            ),
        ]
        with capsys.disabled():
            print("\n" + "\n".join(lines))
        assert edges > max(DATA_CHANGE_SCAN_LIMIT_SHARES) * SCHEMA_CHANGE_STAGED_DATA_CHANGE_SCAN_LIMIT
        assert data_changes == [{"kind": kind, "count": 0, "more": True} for kind in sorted(kinds)]


@pytest.mark.timeout(3600)
class TestBenchmarkStagedDataChangesReadOfOwnWrites(StagedDataChangesReadBenchmark):
    """A read of the data changes of an impact after its own branch wrote more edges than the scan limit.

    The branch creates nodes of the kind that the staged change changes, so the count reads the node of every edge
    that it scans.
    """

    def test_read_above_the_scan_limit(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        impact_branch: str,
        wide_schema: GeneratedSchema,
        benchmark: Any,
        exec_async: Callable[..., Any],
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        writes: BranchWrites = exec_async(
            self.start_writes, db=db, schema=wide_schema, branch_name=impact_branch, kind=wide_schema.changed_kind
        )
        edges = exec_async(
            self.write_up_to,
            db=db,
            schema=wide_schema,
            writes=writes,
            share_of_the_limit=DATA_CHANGE_OWN_WRITES_ABOVE_THE_LIMIT,
        )

        seconds, data_changes = self.measure_read(
            client=client, branch_name=impact_branch, benchmark=benchmark, exec_async=exec_async
        )

        kinds = [wide_schema.changed_kind, wide_schema.extended_kind]
        lines = [
            f"Read of data_changes, scan limit {SCHEMA_CHANGE_STAGED_DATA_CHANGE_SCAN_LIMIT} edges",
            report_line(
                name=f"after {edges} edges written by the branch of the impact (above the limit)", seconds=seconds
            ),
            f"Count of the data changes after {edges} edges written by the branch of the impact, by scan limit",
            *self.time_counts(
                db=db,
                branch_name=impact_branch,
                kinds=kinds,
                since=writes.since,
                shares_of_the_limit=DATA_CHANGE_OWN_SCAN_LIMIT_SHARES,
                exec_async=exec_async,
            ),
        ]
        with capsys.disabled():
            print("\n" + "\n".join(lines))
        assert edges > max(DATA_CHANGE_OWN_SCAN_LIMIT_SHARES) * SCHEMA_CHANGE_STAGED_DATA_CHANGE_SCAN_LIMIT
        counts = {entry["kind"]: entry["count"] for entry in data_changes}
        assert 0 < counts[wide_schema.changed_kind] <= writes.nodes
        assert counts[wide_schema.extended_kind] == 0
        assert [entry["more"] for entry in data_changes] == [True, True]
