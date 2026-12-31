from __future__ import annotations

import asyncio
import shutil
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
import yaml
from infrahub_sdk.protocols import CoreGeneratorDefinition, CoreProposedChange, CoreStandardGroup
from infrahub_sdk.schema import AttributeSchema as Attr
from infrahub_sdk.schema import NodeSchema, SchemaRoot
from infrahub_sdk.schema.main import AttributeKind
from infrahub_sdk.testing.docker import TestInfrahubDockerClient
from infrahub_sdk.testing.repository import GitRepo
from infrahub_sdk.testing.schemas.car_person import TESTING_CAR, TESTING_PERSON, SchemaCarPerson
from prefect.client.orchestration import PrefectClient
from prefect.client.schemas.filters import (
    FlowFilter,
    FlowFilterName,
    FlowRunFilter,
    FlowRunFilterExpectedStartTime,
    FlowRunFilterTags,
)

from infrahub.core.constants import InfrahubKind
from infrahub.telemetry.task_manager import (
    REPORTED_WORKFLOW_NAMES,
    TASK_MANAGER_READ_DEADLINE_SECONDS,
    count_started_validators,
    gather_workflow_runs,
)
from tests.helpers.constants import PREFECT_EVENT_WAIT_SECONDS
from tests.helpers.fixtures import get_fixtures_dir

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sdk import InfrahubClient

    from infrahub.telemetry.models import TelemetryWorkflowRunData

pytestmark = pytest.mark.shard_a

type RunCounts = dict[tuple[str, str | None], int | None]

REPOSITORY_NAME = "car-dealership"
# Two minutes in total: on a loaded runner the import outlasts the SDK's default 30-second wait.
REPOSITORY_SYNC_INTERVAL_SECONDS = 5
REPOSITORY_SYNC_RETRIES = 24
POLL_INTERVAL_SECONDS = 2
# Below the 5-minute limit of one test, so a count that never arrives fails on the assertion.
WORKFLOW_WAIT_SECONDS = 240
PROPOSED_CHANGE_BRANCH = "usage-counts"
GENERATOR_DEFINITIONS = ("cartags", "cartags_convert_response", "cartags_upper", "cartags_title", "cartags_failing")
ENDED_STATES = {"COMPLETED", "FAILED", "CRASHED", "CANCELLED"}

FAILING_GENERATOR = """from infrahub_sdk.generator import InfrahubGenerator


class Generator(InfrahubGenerator):
    async def generate(self, data: dict) -> None:
        raise RuntimeError("This generator fails on purpose")
"""

FAILING_TRANSFORM = """from typing import Any

from infrahub_sdk.transforms import InfrahubTransform


class FailingTransform(InfrahubTransform):
    query = "person_with_cars"
    timeout = 10

    async def transform(self, data: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("This transformation fails on purpose")
"""

FAILING_TEMPLATE = "Name: {{ data.TestingPerson.edges[0].node.missing_attribute.value.more }}\n"

RUN_GENERATOR_DEFINITION = """
mutation RunGeneratorDefinition($id: String!) {
  CoreGeneratorDefinitionRun(data: {id: $id}, wait_until_completion: false) {
    ok
  }
}
"""

# The target group has 2 people, and the repository has 4 generator definitions and 5 artifact definitions
# that work, and 1 of each that raises. The import of the repository on the default branch runs the global check
# definition once and the other check definition once for each of the 2 people.
RUNS_OUTSIDE_A_PROPOSED_CHANGE: RunCounts = {
    ("generator-run", "COMPLETED"): 8,
    ("generator-run", "FAILED"): 2,
    ("artifact-generate", "COMPLETED"): 10,
    ("artifact-generate", "FAILED"): 2,
    ("transform_render_python", "COMPLETED"): 1,
    ("transform_render_python", "FAILED"): 1,
    ("transform_render_jinja2_template", "COMPLETED"): 1,
    ("transform_render_jinja2_template", "FAILED"): 1,
    ("git-repository-run-user-check", "COMPLETED"): 3,
}
# The proposed change affects 1 person and 1 car: the 4 generator definitions that run inside a proposed change
# and the 6 artifact definitions run for that person, the check definition that targets the people runs for that
# person only, and the global check definition, whose query reads the cars, runs once.
RUNS_INSIDE_A_PROPOSED_CHANGE: RunCounts = {
    ("run-generator-as-check", "COMPLETED"): 4,
    ("git-repository-check-artifact-create", "COMPLETED"): 6,
    ("git-repository-run-user-check", "COMPLETED"): 2,
}
PIPELINE_RUNS: RunCounts = {("proposed-changed-pipeline", "COMPLETED"): 1}
# One validator starts for each definition that runs inside a proposed change and one for the repository, and
# the data integrity validator sends no started event.
STARTED_VALIDATORS: dict[str, int | None] = {
    "CoreArtifactValidator": 6,
    "CoreDataValidator": 0,
    "CoreGeneratorValidator": 4,
    "CoreRepositoryValidator": 1,
    "CoreSchemaValidator": 0,
    "CoreUserValidator": 2,
}


def add_run_counts(*counts: RunCounts) -> RunCounts:
    """Add up the runs of each workflow and state over ``counts``."""
    total: RunCounts = {}
    for count in counts:
        for key, runs in count.items():
            total[key] = (total.get(key) or 0) + (runs or 0)
    return total


def read_window() -> tuple[datetime, datetime]:
    """Return a window that holds every run and event of the deployment under test."""
    now = datetime.now(tz=UTC)
    return now - timedelta(days=1), now + timedelta(minutes=5)


def run_counts(rows: list[TelemetryWorkflowRunData]) -> RunCounts:
    return {(row.workflow, row.state.value if row.state else None): row.runs for row in rows}


async def read_run_rows(task_manager_port: int) -> list[TelemetryWorkflowRunData]:
    window_start, window_end = read_window()
    async with PrefectClient(api=f"http://localhost:{task_manager_port}/api/") as prefect:
        return await gather_workflow_runs(
            client=prefect,
            window_start=window_start,
            window_end=window_end,
            read_deadline_seconds=TASK_MANAGER_READ_DEADLINE_SECONDS,
        )


async def wait_for_run_counts(task_manager_port: int, expected: RunCounts) -> list[TelemetryWorkflowRunData]:
    """Read the run rows until they hold ``expected`` or the wait ends, and return the last read."""
    rows = await read_run_rows(task_manager_port=task_manager_port)
    for _ in range(WORKFLOW_WAIT_SECONDS // POLL_INTERVAL_SECONDS):
        if run_counts(rows) == expected:
            break
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
        rows = await read_run_rows(task_manager_port=task_manager_port)
    return rows


async def count_runs_of_the_deleted_branch(task_manager_port: int) -> int:
    """Count the runs of the workflows inside a proposed change that carry the deleted branch tag."""
    workflows = [workflow for workflow, _ in RUNS_INSIDE_A_PROPOSED_CHANGE]
    async with PrefectClient(api=f"http://localhost:{task_manager_port}/api/") as prefect:
        runs = await prefect.read_flow_runs(
            flow_filter=FlowFilter(name=FlowFilterName(any_=workflows)),
            flow_run_filter=FlowRunFilter(
                tags=FlowRunFilterTags(all_=[f"infrahub.app/deleted-branch/{PROPOSED_CHANGE_BRANCH}"])
            ),
        )
    return len(runs)


async def wait_for_runs_of_the_deleted_branch(task_manager_port: int, expected: int) -> int:
    """Count the runs of the deleted branch until there are ``expected`` or the wait ends, and return the last count."""
    count = await count_runs_of_the_deleted_branch(task_manager_port=task_manager_port)
    for _ in range(WORKFLOW_WAIT_SECONDS // POLL_INTERVAL_SECONDS):
        if count == expected:
            break
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
        count = await count_runs_of_the_deleted_branch(task_manager_port=task_manager_port)
    return count


async def read_started_validators(task_manager_port: int) -> dict[str, int | None]:
    window_start, window_end = read_window()
    async with PrefectClient(api=f"http://localhost:{task_manager_port}/api/") as prefect:
        return await count_started_validators(
            client=prefect,
            read_kinds=lambda: list(STARTED_VALIDATORS),
            window_start=window_start,
            window_end=window_end,
            read_deadline_seconds=TASK_MANAGER_READ_DEADLINE_SECONDS,
        )


async def wait_for_started_validators(task_manager_port: int, expected: dict[str, int | None]) -> dict[str, int | None]:
    """Count the started validators until the counts equal ``expected`` or the wait ends, and return the last count."""
    counts = await read_started_validators(task_manager_port=task_manager_port)
    for _ in range(PREFECT_EVENT_WAIT_SECONDS // POLL_INTERVAL_SECONDS):
        if counts == expected:
            break
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
        counts = await read_started_validators(task_manager_port=task_manager_port)
    return counts


class TestTelemetryUsageCounts(TestInfrahubDockerClient, SchemaCarPerson):
    """The run rows and the validator counts of the telemetry report after the reported workflows ran on a deployment.

    The tests run in order on one deployment, and each one adds to the runs of the tests before it.
    """

    @pytest.fixture(scope="class")
    def infrahub_version(self) -> str:
        return "local"

    @pytest.fixture(scope="class")
    def testing_tag_base(self) -> NodeSchema:
        return NodeSchema(
            name="Tag",
            namespace="Testing",
            include_in_menu=True,
            label="Tag",
            default_filter="name__value",
            order_by=["name__value"],
            display_label="name__value",
            uniqueness_constraints=[["name__value"]],
            attributes=[
                Attr(name="name", kind=AttributeKind.TEXT, unique=True),
                Attr(name="description", kind=AttributeKind.TEXT, optional=True),
            ],
        )

    @pytest.fixture(scope="class")
    def initial_schema(
        self,
        schema_car_base: NodeSchema,
        schema_person_base: NodeSchema,
        schema_manufacturer_base: NodeSchema,
        testing_tag_base: NodeSchema,
    ) -> SchemaRoot:
        person_schema = schema_person_base.model_copy(deep=True)
        person_schema.inherit_from = [InfrahubKind.ARTIFACTTARGET]
        return SchemaRoot(
            version="1.0",
            nodes=[person_schema, schema_car_base, schema_manufacturer_base, testing_tag_base],
        )

    @pytest.fixture(scope="class")
    def repository_source(self, tmp_directory: Path) -> Path:
        """The car-dealership repository with a generator, an artifact definition and a template that raise."""
        source = tmp_directory / "car-dealership-source"
        shutil.copytree(get_fixtures_dir() / "repos" / REPOSITORY_NAME / "initial__main", source)
        (source / "generators" / "cartags_failing.py").write_text(FAILING_GENERATOR, encoding="utf-8")
        (source / "transforms" / "failing_transform.py").write_text(FAILING_TRANSFORM, encoding="utf-8")
        (source / "templates" / "person_failing.j2").write_text(FAILING_TEMPLATE, encoding="utf-8")

        config_path = source / ".infrahub.yml"
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        config["generator_definitions"].append(
            {
                "name": "cartags_failing",
                "file_path": "generators/cartags_failing.py",
                "targets": "people",
                "query": "cartags",
                "parameters": {"name": "name__value"},
            }
        )
        config["python_transforms"].append(
            {
                "name": "FailingTransform",
                "class_name": "FailingTransform",
                "file_path": "transforms/failing_transform.py",
            }
        )
        config["jinja2_transforms"].append(
            {
                "name": "person_failing",
                "description": "Template that fails on purpose",
                "query": "person_with_cars",
                "template_path": "templates/person_failing.j2",
            }
        )
        config["artifact_definitions"].append(
            {
                "name": "failing report",
                "artifact_name": "car-failing",
                "parameters": {"name": "name__value"},
                "content_type": "application/json",
                "targets": "people",
                "transformation": "FailingTransform",
            }
        )
        config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
        return source

    async def test_load_schema_data_and_repository(
        self,
        client: InfrahubClient,
        default_branch: str,
        initial_schema: SchemaRoot,
        repository_source: Path,
        remote_repos_dir: Path,
    ) -> None:
        await client.schema.wait_until_converged(branch=default_branch)
        response = await client.schema.load(
            schemas=[initial_schema.to_schema_dict()], branch=default_branch, wait_until_converged=True
        )
        assert response.errors == {}

        data = await self.create_initial_data(client=client, branch=default_branch)
        people = data[TESTING_PERSON]
        assert len(people) == 2
        group = await client.create(kind=CoreStandardGroup, name="people", members=[person.id for person in people])
        await group.save()

        repository = GitRepo(name=REPOSITORY_NAME, src_directory=repository_source, dst_directory=remote_repos_dir)
        await repository.add_to_infrahub(client=client)
        in_sync = await repository.wait_for_sync_to_complete(
            client=client, interval=REPOSITORY_SYNC_INTERVAL_SECONDS, retries=REPOSITORY_SYNC_RETRIES
        )
        assert in_sync

    async def test_work_that_raises_outside_a_proposed_change_ends_in_failed(
        self, client: InfrahubClient, task_manager_port: int
    ) -> None:
        # A generator definition that never ran for a person runs for that person inside a proposed change,
        # whether or not the proposed change affects the person.
        for name in GENERATOR_DEFINITIONS:
            definition = await client.get(kind=CoreGeneratorDefinition, name__value=name)
            response = await client.execute_graphql(query=RUN_GENERATOR_DEFINITION, variables={"id": definition.id})
            assert response["CoreGeneratorDefinitionRun"]["ok"]

        statuses: dict[str, int] = {}
        for transformation in (
            "python/PersonWithCarsTransform",
            "python/FailingTransform",
            "jinja2/person_with_cars",
            "jinja2/person_failing",
        ):
            rendered = await client._get(url=f"{client.address}/api/transform/{transformation}?name=John%20Doe")
            statuses[transformation] = rendered.status_code
        assert statuses == {
            "python/PersonWithCarsTransform": 200,
            "python/FailingTransform": 500,
            "jinja2/person_with_cars": 200,
            "jinja2/person_failing": 500,
        }

        rows = await wait_for_run_counts(task_manager_port=task_manager_port, expected=RUNS_OUTSIDE_A_PROPOSED_CHANGE)

        assert run_counts(rows) == RUNS_OUTSIDE_A_PROPOSED_CHANGE
        assert len(rows) == len(RUNS_OUTSIDE_A_PROPOSED_CHANGE)

    async def test_work_that_raises_inside_a_proposed_change_ends_in_completed(
        self, client: InfrahubClient, default_branch: str, task_manager_port: int
    ) -> None:
        await client.branch.create(branch_name=PROPOSED_CHANGE_BRANCH)
        john = await client.get(kind=TESTING_PERSON, name__value="John Doe", branch=PROPOSED_CHANGE_BRANCH)
        john.age.value = 41
        await john.save()
        golf = await client.get(kind=TESTING_CAR, name__value="Golf", branch=PROPOSED_CHANGE_BRANCH)
        golf.name.value = "Golf GTI"
        await golf.save()
        proposed_change = await client.create(
            kind=CoreProposedChange,
            name="usage-counts",
            source_branch=PROPOSED_CHANGE_BRANCH,
            destination_branch=default_branch,
        )
        await proposed_change.save()
        expected = add_run_counts(RUNS_OUTSIDE_A_PROPOSED_CHANGE, RUNS_INSIDE_A_PROPOSED_CHANGE, PIPELINE_RUNS)

        rows = await wait_for_run_counts(task_manager_port=task_manager_port, expected=expected)

        assert run_counts(rows) == expected
        assert len(rows) == len(expected)

    async def test_run_seconds_equal_the_run_time_of_the_listed_runs(self, task_manager_port: int) -> None:
        window_start, window_end = read_window()
        listed: dict[tuple[str, str | None], timedelta] = {}
        async with PrefectClient(api=f"http://localhost:{task_manager_port}/api/") as prefect:
            rows = await gather_workflow_runs(
                client=prefect,
                window_start=window_start,
                window_end=window_end,
                read_deadline_seconds=TASK_MANAGER_READ_DEADLINE_SECONDS,
            )
            for workflow in REPORTED_WORKFLOW_NAMES:
                runs = await prefect.read_flow_runs(
                    flow_filter=FlowFilter(name=FlowFilterName(any_=[workflow])),
                    flow_run_filter=FlowRunFilter(
                        expected_start_time=FlowRunFilterExpectedStartTime(after_=window_start, before_=window_end)
                    ),
                )
                for run in runs:
                    if run.state_type and run.state_type.value in ENDED_STATES:
                        key = (workflow, run.state_type.value)
                        listed[key] = listed.get(key, timedelta()) + run.total_run_time

        listed_seconds = {key: round(total.total_seconds()) for key, total in listed.items()}
        run_seconds = {(row.workflow, row.state.value if row.state else None): row.run_seconds for row in rows}
        assert run_seconds == listed_seconds
        assert listed_seconds["artifact-generate", "COMPLETED"] > 0

    async def test_started_validators_are_counted_per_kind(self, task_manager_port: int) -> None:
        counts = await wait_for_started_validators(task_manager_port=task_manager_port, expected=STARTED_VALIDATORS)

        assert counts == STARTED_VALIDATORS

    async def test_runs_of_a_deleted_branch_stay_in_the_rows(
        self, client: InfrahubClient, task_manager_port: int
    ) -> None:
        expected = add_run_counts(RUNS_OUTSIDE_A_PROPOSED_CHANGE, RUNS_INSIDE_A_PROPOSED_CHANGE, PIPELINE_RUNS)
        assert run_counts(await read_run_rows(task_manager_port=task_manager_port)) == expected

        await client.branch.delete(branch_name=PROPOSED_CHANGE_BRANCH)
        # The 4 generator, 6 artifact and 2 check runs inside the proposed change.
        assert await wait_for_runs_of_the_deleted_branch(task_manager_port=task_manager_port, expected=12) == 12
        rows = await read_run_rows(task_manager_port=task_manager_port)

        assert run_counts(rows) == expected
        assert len(rows) == len(expected)
        assert await read_started_validators(task_manager_port=task_manager_port) == STARTED_VALIDATORS
