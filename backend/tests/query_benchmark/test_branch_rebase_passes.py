"""Time the four passes of a rebase over the edges of a branch, at sizes that the benchmarks of CI cannot create.

The move, the restore and the removal of the stored start times change every edge of the branch that has no end
time. The deletion deletes the edges that the branch ended. The test asserts the number of edges that each pass
changes and writes the times to a report; it asserts no duration.
"""

import json
import statistics
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

import pytest

from infrahub.constants.database import Neo4jRuntime
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.core.query.branch import REBASE_PREVIOUS_FROM_PROPERTY
from infrahub.core.rebase.constants import REBASE_EDGE_BATCH_SIZE
from infrahub.core.rebase.graph_rebaser import BranchGraphRebaser
from infrahub.core.schema import SchemaRoot
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from tests.helpers.constants import NEO4J_ENTERPRISE_IMAGE
from tests.helpers.planner_statistics import refresh_planner_statistics
from tests.helpers.query_benchmark.benchmark_config import BenchmarkConfig
from tests.helpers.query_benchmark.car_person_generators import CarGenerator, PersonGenerator
from tests.helpers.query_benchmark.db_query_profiler import (
    GraphProfileGenerator,
    InfrahubDatabaseProfiler,
    QueryMeasurement,
)
from tests.query_benchmark.conftest import RESULTS_FOLDER
from tests.query_benchmark.utils import start_db_and_create_default_branch

BRANCH_NAME = "rebased-branch"

EDGE_COUNTS = (20_000, 200_000, 400_000)
"""The edges without an end time that the branch holds at each measurement, which are the edges that the move changes."""

OPEN_EDGES_OF_A_CAR = 25
"""The edges without an end time that a car with an owner has on the branch that created it."""

CLOSED_EDGES_OF_A_CAR = 1
"""The edges that the branch ends when it changes the number of seats of a car that it created."""

NBR_RUNS = 5
"""How many times the passes run at each size; the first run of a query text is usually its slowest."""

NEO4J_HEAP_SIZE = "1.00GiB"
NEO4J_PAGECACHE_SIZE = "512.00MiB"
"""The memory that the Neo4j container of the component tests has, which limits the memory of one transaction."""

NEO4J_MEMORY_ENV = {
    "NEO4J_server_memory_heap_initial__size": NEO4J_HEAP_SIZE,
    "NEO4J_server_memory_heap_max__size": NEO4J_HEAP_SIZE,
    "NEO4J_server_memory_pagecache_size": NEO4J_PAGECACHE_SIZE,
}

NEO4J_MEMORY_QUERY = """
CALL dbms.listConfig("server.memory") YIELD name, value
WHERE name IN ["server.memory.heap.max_size", "server.memory.pagecache.size"]
RETURN name, value
"""

BRANCH_EDGE_COUNTS_QUERY = f"""
MATCH ()-[r]->()
WHERE r.branch = $branch_name
RETURN count(CASE WHEN r.to IS NULL THEN 1 END) AS nbr_open_edges, count(r.to) AS nbr_closed_edges,
    count(r.{REBASE_PREVIOUS_FROM_PROPERTY}) AS nbr_edges_with_stored_start_time
"""


@dataclass(frozen=True)
class BranchEdgeCounts:
    nbr_open_edges: int
    nbr_closed_edges: int
    nbr_edges_with_stored_start_time: int


async def count_branch_edges(db: InfrahubDatabaseProfiler, branch_name: str) -> BranchEdgeCounts:
    results = await db.execute_query(
        query=BRANCH_EDGE_COUNTS_QUERY, params={"branch_name": branch_name}, name="benchmark_branch_edge_counts"
    )
    return BranchEdgeCounts(
        nbr_open_edges=results[0]["nbr_open_edges"],
        nbr_closed_edges=results[0]["nbr_closed_edges"],
        nbr_edges_with_stored_start_time=results[0]["nbr_edges_with_stored_start_time"],
    )


class BranchCarGenerator(CarGenerator):
    """Create cars on a branch, then change one value of each car, so that the branch holds edges that it ended."""

    def __init__(self, db: InfrahubDatabaseProfiler, branch: Branch, owner: Node) -> None:
        super().__init__(db=db)
        self.branch = branch
        self.owner = owner

    async def load_data(self, nb_elements: int) -> None:
        for _ in range(nb_elements):
            car = await self.load_car_random_name(branch=self.branch, nbr_seats=4, owner=self.owner)
            car.get_attribute("nbr_seats").value = 2
            await car.save(db=self.db)


@dataclass
class PassTimes:
    """The times of one pass at one size, in seconds, in the order of the runs."""

    query_name: str
    nbr_open_edges: int
    nbr_closed_edges: int
    started_at: float
    seconds: list[float]
    median_seconds: float


def get_pass_times(measurements: list[QueryMeasurement], nbr_closed_edges: dict[int, int]) -> list[PassTimes]:
    measurements_of_pass: dict[tuple[int, str], list[QueryMeasurement]] = defaultdict(list)
    for measurement in measurements:
        assert measurement.nb_elements_loaded is not None
        measurements_of_pass[measurement.nb_elements_loaded, measurement.query_name].append(measurement)
    return [
        PassTimes(
            query_name=query_name,
            nbr_open_edges=nbr_open_edges,
            nbr_closed_edges=nbr_closed_edges[nbr_open_edges],
            started_at=pass_measurements[0].start_time,
            seconds=[measurement.duration for measurement in pass_measurements],
            median_seconds=statistics.median(measurement.duration for measurement in pass_measurements),
        )
        for (nbr_open_edges, query_name), pass_measurements in measurements_of_pass.items()
    ]


async def run_passes(
    graph_rebaser: BranchGraphRebaser, branch: Branch, nbr_open_edges: int, nbr_closed_edges: int
) -> None:
    """Run the passes `NBR_RUNS` times and check the number of edges that each pass changes.

    A run moves the edges, restores them, moves them again and removes the stored start times. The last run also
    deletes the edges that the branch ended, between its second move and its removal, so the deletion runs once.
    """
    for run_index in range(NBR_RUNS):
        assert await graph_rebaser.move(branch=branch, at=Timestamp()) == nbr_open_edges
        assert await graph_rebaser.restore(branch=branch) == nbr_open_edges
        rebase_at = Timestamp()
        assert await graph_rebaser.move(branch=branch, at=rebase_at) == nbr_open_edges
        if run_index == NBR_RUNS - 1:
            assert await graph_rebaser.delete_closed_edges(branch=branch, at=rebase_at) == nbr_closed_edges
        assert await graph_rebaser.remove_start_times(branch=branch) == nbr_open_edges


@pytest.mark.timeout(36000)  # 10 hours
@pytest.mark.parametrize(
    "benchmark_config",
    [
        BenchmarkConfig(neo4j_runtime=Neo4jRuntime.DEFAULT, neo4j_image=NEO4J_ENTERPRISE_IMAGE, load_db_indexes=True),
    ],
)
async def test_branch_rebase_passes(
    benchmark_config: BenchmarkConfig,
    car_person_schema_root: SchemaRoot,
    graph_generator: GraphProfileGenerator,
    increase_query_size_limit: None,
) -> None:
    """Run the four passes on one branch that grows to each size, and report the times of each pass at each size."""
    db, default_branch = await start_db_and_create_default_branch(
        neo4j_image=benchmark_config.neo4j_image,
        load_indexes=benchmark_config.load_db_indexes,
        neo4j_env=NEO4J_MEMORY_ENV,
    )
    neo4j_memory = {result["name"]: result["value"] for result in await db.execute_query(query=NEO4J_MEMORY_QUERY)}
    assert neo4j_memory == {
        "server.memory.heap.max_size": NEO4J_HEAP_SIZE,
        "server.memory.pagecache.size": NEO4J_PAGECACHE_SIZE,
    }
    registry.schema.register_schema(schema=car_person_schema_root, branch=default_branch.name)
    owners = await PersonGenerator(db=db).load_persons(nb_persons=1)
    branch = await create_branch(branch_name=BRANCH_NAME, db=db)
    car_generator = BranchCarGenerator(db=db, branch=branch, owner=next(iter(owners.values())))
    graph_rebaser = BranchGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE)

    nbr_closed_edges: dict[int, int] = {}
    for nbr_open_edges in EDGE_COUNTS:
        nbr_new_cars = (nbr_open_edges - db.nb_elements_loaded) // OPEN_EDGES_OF_A_CAR
        await car_generator.load_data(nb_elements=nbr_new_cars)
        db.increase_nb_elements_loaded(nbr_new_cars * OPEN_EDGES_OF_A_CAR)
        nbr_closed_edges[nbr_open_edges] = nbr_new_cars * CLOSED_EDGES_OF_A_CAR
        await refresh_planner_statistics(db=db)
        assert await count_branch_edges(db=db, branch_name=branch.name) == BranchEdgeCounts(
            nbr_open_edges=nbr_open_edges,
            nbr_closed_edges=nbr_closed_edges[nbr_open_edges],
            nbr_edges_with_stored_start_time=0,
        )

        with db.profile(profile_memory=False):
            await run_passes(
                graph_rebaser=graph_rebaser,
                branch=branch,
                nbr_open_edges=nbr_open_edges,
                nbr_closed_edges=nbr_closed_edges[nbr_open_edges],
            )

        assert await count_branch_edges(db=db, branch_name=branch.name) == BranchEdgeCounts(
            nbr_open_edges=nbr_open_edges, nbr_closed_edges=0, nbr_edges_with_stored_start_time=0
        )
        await verify_graph(db=db)

    pass_times = get_pass_times(measurements=db.measurements, nbr_closed_edges=nbr_closed_edges)
    report = {
        "neo4j_image": benchmark_config.neo4j_image,
        "neo4j_memory": neo4j_memory,
        "batch_size": REBASE_EDGE_BATCH_SIZE,
        "passes": [asdict(times) for times in pass_times],
    }
    output_location = RESULTS_FOLDER / Path(__file__).stem / test_branch_rebase_passes.__name__
    output_location.mkdir(parents=True, exist_ok=True)
    (output_location / "times.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))

    graph_generator.create_graphs(
        measurements=[
            QueryMeasurement(
                duration=times.median_seconds,
                query_name=times.query_name,
                start_time=times.started_at,
                nb_elements_loaded=times.nbr_open_edges,
            )
            for times in pass_times
        ],
        output_location=output_location,
        label=str(benchmark_config),
    )
