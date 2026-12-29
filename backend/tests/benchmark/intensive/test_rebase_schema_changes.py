from __future__ import annotations

import itertools
from dataclasses import dataclass
from time import perf_counter
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.registry import registry
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STEPS_MAX_LIMIT
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeStepStatus
from tests.helpers.schema_load import store_default_branch_schema
from tests.helpers.test_app import TestInfrahubApp

from .merge_part_timer import REBASE, STEP, CallTimer, OperationReport
from .schema_change_scenario import NAMESPACE, benchmark_kind, create_nodes, load_kind

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub_sdk import InfrahubClient
    from pytest_codspeed import BenchmarkFixture

    from infrahub.database import InfrahubDatabase

REBASE_APPLICATION_QUERY = """
query RebaseApplication($branch: String!, $steps_limit: Int) {
  InfrahubSchemaChangeRebaseApplication(branch: $branch) {
    status
    steps(limit: $steps_limit) { edges { node { status schema_change { id } } } }
  }
}
"""


@dataclass(frozen=True)
class RebaseScenario:
    branch_name: str
    schema_changes: int
    nodes: int

    @property
    def title(self) -> str:
        return (
            f"Rebase of {self.branch_name}: {self.schema_changes} schema changes and {self.nodes} created nodes on "
            "each of the two branches, and one kind that both added"
        )

    @property
    def steps_that_run(self) -> int:
        """The number of steps with an operation, one for each schema change that both branches did not make."""
        return 2 * self.schema_changes

    @property
    def steps(self) -> int:
        """The number of stored steps, which includes the addition of the same kind by each branch."""
        return self.steps_that_run + 2


async def read_steps(client: InfrahubClient, branch_name: str) -> list[dict[str, Any]]:
    """Return the steps of the application of the latest rebase of a branch, which must be applied."""
    result = await client.execute_graphql(
        query=REBASE_APPLICATION_QUERY,
        variables={"branch": branch_name, "steps_limit": SCHEMA_CHANGE_STEPS_MAX_LIMIT},
    )
    application = result["InfrahubSchemaChangeRebaseApplication"]
    assert application["status"] == SchemaChangeApplicationStatus.APPLIED.name
    return [edge["node"] for edge in application["steps"]["edges"]]


@pytest.mark.timeout(3600)  # Codspeed runs the setup and the rebase of each case twice.
class TestBenchmarkRebaseSchemaChanges(TestInfrahubApp):
    """Rebases of a branch after 1, 3 and 10 schema changes on each branch, when both branches created nodes of the kind.

    Each rebase prints its duration and the duration of its parts.
    """

    @pytest.fixture(scope="class")
    async def stored_default_branch_schema(self, db: InfrahubDatabase, initialize_registry: None) -> None:
        """Store the schema of the default branch, as an instance does when it first starts."""
        await store_default_branch_schema(db=db)

    @pytest.fixture(scope="class")
    def scenario_numbers(self) -> itertools.count[int]:
        """Number each scenario, so that each one has a kind and a branch of its own."""
        return itertools.count(start=1)

    async def prepare_rebase(
        self, client: InfrahubClient, number: int, schema_changes: int, nodes: int
    ) -> RebaseScenario:
        """Rebase a new branch once with one step, then make the schema changes and create the nodes on each branch.

        The measured rebase deletes the application of the first one. It leaves out the two operations that add the kind of
        both branches, so it deletes the definition and the schema change of that kind from the branch.
        """
        kind_name = f"Bench{number:03d}"
        default_branch_name = registry.default_branch
        await load_kind(client, benchmark_kind(kind_name, schema_changes=0), branch_name=default_branch_name)
        branch = await client.branch.create(branch_name=f"bench-rebase-{number:03d}", sync_with_git=False)
        await load_kind(
            client, benchmark_kind(kind_name, schema_changes=0, text_attribute="note"), branch_name=default_branch_name
        )
        assert await client.branch.rebase(branch_name=branch.name)
        [step] = await read_steps(client, branch_name=branch.name)
        assert step["status"] == SchemaChangeStepStatus.APPLIED.name

        for branch_name, text_attribute in ((default_branch_name, "note"), (branch.name, "description")):
            for position in range(1, schema_changes + 1):
                kind = benchmark_kind(
                    kind_name,
                    schema_changes=position,
                    text_attribute=text_attribute,
                    added_prefix=f"added_with_{text_attribute}",
                )
                await load_kind(client, kind, branch_name=branch_name)
            kind_of_both = benchmark_kind(f"Both{number:03d}", schema_changes=0)
            await load_kind(client, kind_of_both, branch_name=branch_name)
            await create_nodes(
                client,
                f"{NAMESPACE}{kind_name}",
                branch_name=branch_name,
                names=[f"node-with-{text_attribute}-{position}" for position in range(nodes)],
            )
        return RebaseScenario(branch_name=branch.name, schema_changes=schema_changes, nodes=nodes)

    @pytest.mark.parametrize(("schema_changes", "nodes"), [(1, 100), (3, 100), (10, 100), (3, 1000)])
    def test_rebase(
        self,
        client: InfrahubClient,
        stored_default_branch_schema: None,
        scenario_numbers: itertools.count[int],
        schema_changes: int,
        nodes: int,
        benchmark: BenchmarkFixture,
        exec_async: Callable[..., Any],
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        reports: list[OperationReport] = []
        scenarios: list[RebaseScenario] = []

        def setup() -> tuple[tuple[RebaseScenario], dict[str, Any]]:
            scenario = exec_async(
                self.prepare_rebase,
                client=client,
                number=next(scenario_numbers),
                schema_changes=schema_changes,
                nodes=nodes,
            )
            scenarios.append(scenario)
            return (scenario,), {}

        def rebase(scenario: RebaseScenario) -> None:
            with CallTimer(REBASE.functions) as timer:
                started = perf_counter()
                exec_async(client.branch.rebase, branch_name=scenario.branch_name)
                seconds = perf_counter() - started
            reports.append(OperationReport(operation=REBASE, title=scenario.title, seconds=seconds, timer=timer))

        benchmark.pedantic(rebase, setup=setup, rounds=1, iterations=1)

        with capsys.disabled():
            for report in reports:
                print(f"\n{report.render()}")
        for scenario, report in zip(scenarios, reports, strict=True):
            assert len(report.timer.calls[STEP]) == scenario.steps_that_run
            steps = exec_async(read_steps, client=client, branch_name=scenario.branch_name)
            assert len(steps) == scenario.steps
            assert [step["status"] for step in steps].count(
                SchemaChangeStepStatus.APPLIED.name
            ) == scenario.steps_that_run
            # The rebase deletes the schema change of the branch that adds the kind of both branches, and keeps its step.
            assert [step["schema_change"] for step in steps].count(None) == 1
