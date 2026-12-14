from __future__ import annotations

import itertools
import statistics
from dataclasses import dataclass
from http import HTTPStatus
from time import perf_counter
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.staging.branch_schema_reader import BranchSchemaReader
from infrahub.core.schema_change.staging.operation_checker import StagedOperationChecker
from infrahub.core.schema_change.staging.staged_schema import StagedSchemaProvider
from infrahub.core.schema_change.staging.staged_schema_cache_registry import get_staged_schema_cache
from tests.helpers.schema_load import store_default_branch_schema, widget_file
from tests.helpers.test_app import TestInfrahubAppHoldingWorkflows

from .merge_part_timer import OTHER, CallTimer, TimedFunction, report_line
from .staged_schema_files import (
    base_models_files,
    example_extension_files,
    load_schema_files,
    staged_base_models_file,
)
from .staged_schema_generator import GeneratedSchema, delete_graph

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable

    from infrahub_sdk import InfrahubClient
    from pytest_codspeed import BenchmarkFixture

    from infrahub.database import InfrahubDatabase
    from tests.adapters.workflow import HoldingWorkflowExecution
    from tests.helpers.test_client import InfrahubTestClient

SCHEMA_READ_REPEATS = 5
"""The number of reads without `staged`, and of repeated reads with it, whose median the report gives."""

STAGED_SCHEMA_BUILD = "build of the staged schema"
FIRST_CALL_PARTS: dict[str, TimedFunction] = {
    STAGED_SCHEMA_BUILD: TimedFunction(StagedSchemaProvider.get),
    "read of the schemas of the branch and the default branch, with their copies": TimedFunction(
        BranchSchemaReader.read_copy
    ),
    "operation check, which processes the schema": TimedFunction(StagedOperationChecker.check),
    "purge of the node cache of the copy": TimedFunction(SchemaBranch.purge_unused_cache_entries),
}
"""The functions that the report of a first read with `staged=true` times, by the part that each one does."""


@dataclass(frozen=True)
class SchemaReadReport:
    """The durations of `GET /api/schema` of one branch, without `staged`, then with it for the first time and again."""

    title: str
    current_seconds: list[float]
    first_staged_seconds: float
    repeated_staged_seconds: list[float]
    timer: CallTimer
    """The parts of the first read with `staged=true`."""

    def render(self) -> str:
        current = statistics.median(self.current_seconds)
        repeated = statistics.median(self.repeated_staged_seconds)
        [build] = [call.duration for call in self.timer.calls[STAGED_SCHEMA_BUILD]]
        build_parts = [
            (name, sum(call.duration for call in self.timer.calls[name]))
            for name in FIRST_CALL_PARTS
            if name != STAGED_SCHEMA_BUILD
        ]
        return "\n".join(
            [
                self.title,
                report_line(name="GET /api/schema, median without staged", seconds=current),
                report_line(name="GET /api/schema?staged=true, first call", seconds=self.first_staged_seconds),
                report_line(name=STAGED_SCHEMA_BUILD, seconds=build, indent=4),
                *(report_line(name=name, seconds=seconds, indent=6) for name, seconds in build_parts),
                report_line(name=OTHER, seconds=build - sum(seconds for _, seconds in build_parts), indent=6),
                report_line(
                    name="response built from the staged schema", seconds=self.first_staged_seconds - build, indent=4
                ),
                report_line(name="GET /api/schema?staged=true, median of the repeated calls", seconds=repeated),
                f"  first call / without staged: {self.first_staged_seconds / current:.2f}",
                f"  repeated call / without staged: {repeated / current:.2f}",
                f"  calls without staged: {format_seconds(self.current_seconds)}",
                f"  repeated calls with staged: {format_seconds(self.repeated_staged_seconds)}",
            ]
        )


def format_seconds(durations: list[float]) -> str:
    return ", ".join(f"{seconds:.3f} s" for seconds in durations)


async def read_schema(test_client: InfrahubTestClient, token: str, url: str) -> tuple[float, dict[str, Any]]:
    """Return the duration and the body of a read of the schema."""
    started = perf_counter()
    response = await test_client.get(url, headers={"X-INFRAHUB-KEY": token})
    seconds = perf_counter() - started
    assert response.status_code == HTTPStatus.OK, response.text
    return seconds, response.json()


async def stage_with_held_calculation(
    *,
    test_client: InfrahubTestClient,
    token: str,
    client: InfrahubClient,
    workflow: HoldingWorkflowExecution,
    branch_name: str,
    file: dict[str, Any],
) -> None:
    """Create the branch and stage the file on it; its calculation is held and never runs, as a read with `staged=true` does not use it."""
    await client.branch.create(branch_name=branch_name, sync_with_git=False)
    with workflow.hold() as held:
        staged = await test_client.post(
            f"/api/schema/stage?branch={branch_name}", json={"schemas": [file]}, headers={"X-INFRAHUB-KEY": token}
        )
    assert staged.status_code == HTTPStatus.ACCEPTED, staged.text
    assert len(held) == 1


async def read_schemas(test_client: InfrahubTestClient, token: str, branch_name: str, title: str) -> SchemaReadReport:
    """Read the schema of the branch without `staged`, then with it, first with an empty cache and then again."""
    url = f"/api/schema?branch={branch_name}"
    current = [await read_schema(test_client=test_client, token=token, url=url) for _ in range(SCHEMA_READ_REPEATS)]

    get_staged_schema_cache().clear(branch=branch_name)
    with CallTimer(FIRST_CALL_PARTS) as timer:
        first_seconds, first_body = await read_schema(test_client=test_client, token=token, url=f"{url}&staged=true")
    repeated = [
        await read_schema(test_client=test_client, token=token, url=f"{url}&staged=true")
        for _ in range(SCHEMA_READ_REPEATS)
    ]

    assert first_body["main"] != current[0][1]["main"]
    assert {body["main"] for _, body in repeated} == {first_body["main"]}
    return SchemaReadReport(
        title=title,
        current_seconds=[seconds for seconds, _ in current],
        first_staged_seconds=first_seconds,
        repeated_staged_seconds=[seconds for seconds, _ in repeated],
        timer=timer,
    )


class StagedSchemaReadBenchmark(TestInfrahubAppHoldingWorkflows):
    """Times `GET /api/schema` of a branch with a staged schema change, with and without `staged=true`, in one worker."""

    @pytest.fixture(scope="class")
    async def stored_default_branch_schema(
        self, db: InfrahubDatabase, initialize_registry: None
    ) -> AsyncGenerator[None]:
        """Store the schema of the default branch, as an instance does when it first starts, and empty the graph after the class."""
        await store_default_branch_schema(db=db)
        yield
        await delete_graph(db=db)

    @pytest.fixture(scope="class")
    def scenario_numbers(self) -> itertools.count[int]:
        """Number each run, so that each one stages on a branch of its own."""
        return itertools.count(start=1)

    def measure_reads(
        self,
        *,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        token: str,
        workflow: HoldingWorkflowExecution,
        scenario_numbers: itertools.count[int],
        branch_prefix: str,
        file: dict[str, Any],
        title: str,
        benchmark: BenchmarkFixture,
        exec_async: Callable[..., Any],
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Stage the file on a new branch for each run of the benchmark, then time the reads of its schema."""
        reports: list[SchemaReadReport] = []

        def setup() -> tuple[tuple[str], dict[str, Any]]:
            branch_name = f"{branch_prefix}-{next(scenario_numbers):03d}"
            exec_async(
                stage_with_held_calculation,
                test_client=test_client,
                token=token,
                client=client,
                workflow=workflow,
                branch_name=branch_name,
                file=file,
            )
            return (branch_name,), {}

        def read(branch_name: str) -> None:
            reports.append(
                exec_async(read_schemas, test_client=test_client, token=token, branch_name=branch_name, title=title)
            )

        benchmark.pedantic(read, setup=setup, rounds=1, iterations=1)

        assert reports
        with capsys.disabled():
            for report in reports:
                print(f"\n{report.render()}")


@pytest.mark.timeout(3600)
class TestBenchmarkStagedSchemaReadsOfCoreModels(StagedSchemaReadBenchmark):
    """The core models, with one kind added by the staged change."""

    def test_schema_reads(
        self,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        workflow_local: HoldingWorkflowExecution,
        stored_default_branch_schema: None,
        scenario_numbers: itertools.count[int],
        benchmark: BenchmarkFixture,
        exec_async: Callable[..., Any],
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        self.measure_reads(
            client=client,
            test_client=test_client,
            token=api_admin_token,
            workflow=workflow_local,
            scenario_numbers=scenario_numbers,
            branch_prefix="staged-core",
            file=widget_file([{"name": "name", "kind": "Text"}]),
            title="Schema reads of the core models, with a staged change that adds one kind",
            benchmark=benchmark,
            exec_async=exec_async,
            capsys=capsys,
        )


@pytest.mark.timeout(3600)
class TestBenchmarkStagedSchemaReadsOfBaseModels(StagedSchemaReadBenchmark):
    """The core models with `models/base/` and the extensions of `models/examples/`."""

    @pytest.fixture(scope="class")
    async def base_models(
        self, test_client: InfrahubTestClient, api_admin_token: str, stored_default_branch_schema: None
    ) -> None:
        await load_schema_files(
            test_client=test_client, token=api_admin_token, files=[*base_models_files(), *example_extension_files()]
        )

    def test_schema_reads(
        self,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        workflow_local: HoldingWorkflowExecution,
        base_models: None,
        scenario_numbers: itertools.count[int],
        benchmark: BenchmarkFixture,
        exec_async: Callable[..., Any],
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        self.measure_reads(
            client=client,
            test_client=test_client,
            token=api_admin_token,
            workflow=workflow_local,
            scenario_numbers=scenario_numbers,
            branch_prefix="staged-base",
            file=staged_base_models_file(),
            title=(
                "Schema reads of the core models, models/base and the models/examples extensions, with a staged "
                "change to two organization kinds"
            ),
            benchmark=benchmark,
            exec_async=exec_async,
            capsys=capsys,
        )


@pytest.mark.timeout(3600)
class TestBenchmarkStagedSchemaReadsOfGeneratedSchema(StagedSchemaReadBenchmark):
    """The core models with a generated schema of many kinds and no node: a read with `staged=true` reads no data."""

    @pytest.fixture(scope="class")
    def generated_schema(self) -> GeneratedSchema:
        return GeneratedSchema()

    @pytest.fixture(scope="class")
    async def generated_kinds(
        self,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        stored_default_branch_schema: None,
        generated_schema: GeneratedSchema,
    ) -> None:
        await load_schema_files(test_client=test_client, token=api_admin_token, files=[generated_schema.schema_file()])

    def test_schema_reads(
        self,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        workflow_local: HoldingWorkflowExecution,
        generated_schema: GeneratedSchema,
        generated_kinds: None,
        scenario_numbers: itertools.count[int],
        benchmark: BenchmarkFixture,
        exec_async: Callable[..., Any],
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        self.measure_reads(
            client=client,
            test_client=test_client,
            token=api_admin_token,
            workflow=workflow_local,
            scenario_numbers=scenario_numbers,
            branch_prefix="staged-generated",
            file=generated_schema.staged_schema_file(),
            title=(
                f"Schema reads of the core models and a generated schema of {generated_schema.kind_count} kinds, "
                "with a staged change to two of them"
            ),
            benchmark=benchmark,
            exec_async=exec_async,
            capsys=capsys,
        )
