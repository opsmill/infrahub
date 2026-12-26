from __future__ import annotations

import itertools
from dataclasses import dataclass
from time import perf_counter
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.registry import registry
from tests.helpers.schema_load import store_default_branch_schema
from tests.helpers.test_app import TestInfrahubApp

from .merge_part_timer import MERGE, STEP, CallTimer, OperationReport
from .schema_change_scenario import NAMESPACE, benchmark_kind, create_nodes, load_kind

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase


@dataclass(frozen=True)
class MergeScenario:
    branch_name: str
    schema_changes: int
    nodes: int

    @property
    def title(self) -> str:
        return (
            f"Merge of {self.branch_name}: {self.schema_changes} schema changes, "
            f"{self.nodes} nodes created on the default branch"
        )


@pytest.mark.timeout(3600)  # Codspeed runs the setup and the merge of each case twice.
class TestBenchmarkMergeSchemaChanges(TestInfrahubApp):
    """Merges of a branch with 0, 1, 3 and 10 schema changes, after the default branch created nodes of the kind.

    Each merge prints its duration and the duration of its parts.
    """

    @pytest.fixture(scope="class")
    async def stored_default_branch_schema(self, db: InfrahubDatabase, initialize_registry: None) -> None:
        """Store the schema of the default branch, as an instance does when it first starts."""
        await store_default_branch_schema(db=db)

    @pytest.fixture(scope="class")
    def scenario_numbers(self) -> itertools.count[int]:
        """Number each scenario, so that each one has a kind and a branch of its own."""
        return itertools.count(start=1)

    async def prepare_merge(
        self, client: InfrahubClient, number: int, schema_changes: int, nodes: int
    ) -> MergeScenario:
        """Create a branch with the schema changes and one node, then create the nodes on the default branch."""
        kind_name = f"Bench{number:03d}"
        kind = f"{NAMESPACE}{kind_name}"
        default_branch_name = registry.default_branch
        await load_kind(client, benchmark_kind(kind_name, schema_changes=0), branch_name=default_branch_name)

        branch = await client.branch.create(branch_name=f"bench-merge-{number:03d}", sync_with_git=False)
        for position in range(1, schema_changes + 1):
            await load_kind(client, benchmark_kind(kind_name, schema_changes=position), branch_name=branch.name)
        await create_nodes(client, kind, branch_name=branch.name, names=["created-on-the-branch"])

        await create_nodes(
            client, kind, branch_name=default_branch_name, names=[f"node-{position}" for position in range(nodes)]
        )
        return MergeScenario(branch_name=branch.name, schema_changes=schema_changes, nodes=nodes)

    @pytest.mark.parametrize("nodes", [100, 1000])
    @pytest.mark.parametrize("schema_changes", [0, 1, 3, 10])
    def test_merge(
        self,
        client: InfrahubClient,
        stored_default_branch_schema: None,
        scenario_numbers: itertools.count[int],
        schema_changes: int,
        nodes: int,
        benchmark: Any,
        exec_async: Callable[..., Any],
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        reports: list[OperationReport] = []

        def setup() -> tuple[tuple[MergeScenario], dict[str, Any]]:
            scenario = exec_async(
                self.prepare_merge,
                client=client,
                number=next(scenario_numbers),
                schema_changes=schema_changes,
                nodes=nodes,
            )
            return (scenario,), {}

        def merge(scenario: MergeScenario) -> None:
            with CallTimer(MERGE.functions) as timer:
                started = perf_counter()
                exec_async(client.branch.merge, branch_name=scenario.branch_name)
                seconds = perf_counter() - started
            reports.append(OperationReport(operation=MERGE, title=scenario.title, seconds=seconds, timer=timer))

        benchmark.pedantic(merge, setup=setup, rounds=1, iterations=1)

        with capsys.disabled():
            for report in reports:
                print(f"\n{report.render()}")
        for report in reports:
            assert len(report.timer.calls[STEP]) == schema_changes
