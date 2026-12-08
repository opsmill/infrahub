from __future__ import annotations

import itertools
from dataclasses import dataclass
from time import perf_counter
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.registry import registry
from infrahub.core.timestamp import Timestamp
from tests.helpers.test_app import TestInfrahubApp

from .merge_part_timer import MERGE_PARTS, STEP, CallTimer, MergeReport

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase

SCHEMA_FILE_VERSION = "1.0"
NAMESPACE = "Testing"
DESCRIPTION_MAX_LENGTH = 1000
ADDED_ATTRIBUTE_DEFAULT_VALUE = "benchmark"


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


def benchmark_kind(name: str, schema_changes: int) -> dict[str, Any]:
    """Return a kind as the branch defines it after `schema_changes` schema changes.

    Each schema change adds an attribute with a default value, which runs a migration, and lowers the maximum length
    of the description, which runs a validation.
    """
    description: dict[str, Any] = {"name": "description", "kind": "Text", "optional": True}
    if schema_changes:
        description["max_length"] = DESCRIPTION_MAX_LENGTH - schema_changes
    return {
        "name": name,
        "namespace": NAMESPACE,
        "attributes": [
            {"name": "name", "kind": "Text", "unique": True},
            description,
            *(
                {
                    "name": f"added_{position}",
                    "kind": "Text",
                    "optional": True,
                    "default_value": ADDED_ATTRIBUTE_DEFAULT_VALUE,
                }
                for position in range(1, schema_changes + 1)
            ),
        ],
    }


async def load_kind(client: InfrahubClient, kind: dict[str, Any], branch_name: str) -> None:
    response = await client.schema.load(schemas=[{"version": SCHEMA_FILE_VERSION, "nodes": [kind]}], branch=branch_name)
    assert response.errors == {}, response.errors
    assert response.schema_updated


async def create_nodes(client: InfrahubClient, kind: str, branch_name: str, names: list[str]) -> None:
    await client.schema.get(kind=kind, branch=branch_name, refresh=True)
    batch = await client.create_batch()
    for name in names:
        node = await client.create(kind=kind, branch=branch_name, name=name, description=name)
        batch.add(task=node.save, node=node)
    async for _ in batch.execute():
        pass


@pytest.mark.timeout(3600)  # Codspeed runs the setup and the merge of each case twice.
class TestBenchmarkMergeSchemaChanges(TestInfrahubApp):
    """Merges of a branch with 0, 1, 3 and 10 schema changes, after the default branch created nodes of the kind.

    Each merge prints its duration and the duration of its parts.
    """

    @pytest.fixture(scope="class")
    async def stored_default_branch_schema(self, db: InfrahubDatabase, initialize_registry: None) -> None:
        """Store the schema of the default branch, as an instance does when it first starts."""
        default_branch = registry.get_branch_from_registry(branch=registry.default_branch)
        schema = registry.schema.get_schema_branch(name=default_branch.name)
        await registry.schema.load_schema_to_db(schema=schema, db=db, branch=default_branch, at=Timestamp())
        default_branch.update_schema_hash()
        await default_branch.save(db=db)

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
        reports: list[MergeReport] = []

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
            with CallTimer(MERGE_PARTS) as timer:
                started = perf_counter()
                exec_async(client.branch.merge, branch_name=scenario.branch_name)
                seconds = perf_counter() - started
            reports.append(MergeReport(title=scenario.title, seconds=seconds, timer=timer))

        benchmark.pedantic(merge, setup=setup, rounds=1, iterations=1)

        with capsys.disabled():
            for report in reports:
                print(f"\n{report.render()}")
        for report in reports:
            assert report.timer is not None
            assert len(report.timer.calls[STEP]) == schema_changes
