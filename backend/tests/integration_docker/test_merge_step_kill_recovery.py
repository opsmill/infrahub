from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from operator import itemgetter
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.batch import InfrahubBatch
from infrahub_sdk.testing.docker import TestInfrahubDockerClient

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient
    from infrahub_testcontainers.container import InfrahubDockerCompose

pytestmark = pytest.mark.shard_b

DEFAULT_BRANCH = "main"
BRANCH_NAME = "merge-step-kill"
RACK_KIND = "TestingRack"
DEVICE_KIND = "TestingDevice"

NBR_DEVICES = 3000
"""The devices that the third schema change migrates, so that its step lasts several poll intervals."""

DEVICE_CREATION_CONCURRENCY = 20
KILLED_STEP_POSITION = 2

STEP_POLL_INTERVAL_SECONDS = 0.2
STEP_RUNNING_TIMEOUT_SECONDS = 180
STATUS_POLL_INTERVAL_SECONDS = 3
# The scan that detects a merge whose worker stopped runs every minute.
DETECTION_TIMEOUT_SECONDS = 180
MERGED_TIMEOUT_SECONDS = 180

NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
HEIGHT: dict[str, Any] = {"name": "height", "kind": "Number", "optional": True}
POSITION: dict[str, Any] = {"name": "position", "kind": "Text", "optional": True}
ASSET_TAG: dict[str, Any] = {"name": "asset_tag", "kind": "Text", "optional": True, "default_value": "unassigned"}

MERGE_APPLICATION_QUERY = """
query ($source_branch: String!) {
  InfrahubSchemaChangeMergeApplication(source_branch: $source_branch) {
    status
    error
    steps { edges { node { position direction status summary } } }
  }
}
"""

BRANCH_MERGE_MUTATION = """
mutation ($name: String!) {
  BranchMerge(data: {name: $name}) { ok }
}
"""

DEVICES_QUERY = """
query {
  TestingDevice { count }
}
"""

DEVICES_WITH_ASSET_TAG_QUERY = """
query {
  TestingDevice(asset_tag__value: "unassigned") { count }
}
"""


def _schema_file(kind_name: str, *attributes: dict[str, Any]) -> dict[str, Any]:
    return {"version": "1.0", "nodes": [{"name": kind_name, "namespace": "Testing", "attributes": list(attributes)}]}


async def _merge_application(client: InfrahubClient) -> dict[str, Any] | None:
    result = await client.execute_graphql(
        query=MERGE_APPLICATION_QUERY, variables={"source_branch": BRANCH_NAME}, branch_name=DEFAULT_BRANCH
    )
    return result["InfrahubSchemaChangeMergeApplication"]


def _step_statuses(application: dict[str, Any] | None) -> list[str]:
    """Return the status of each step of an application in the order of position, and nothing when no application is stored."""
    if application is None:
        return []
    steps = sorted((edge["node"] for edge in application["steps"]["edges"]), key=itemgetter("position"))
    return [step["status"] for step in steps]


async def _wait_for_running_step(client: InfrahubClient, position: int) -> None:
    """Wait until the step at this position of the merge of the branch is running.

    Raises:
        AssertionError: When the step is not running before the deadline, which includes a step that started and
            ended between two polls.

    """
    deadline = time.monotonic() + STEP_RUNNING_TIMEOUT_SECONDS
    statuses: list[str] = []
    while time.monotonic() < deadline:
        statuses = _step_statuses(await _merge_application(client))
        if len(statuses) > position and statuses[position] == "RUNNING":
            return
        if len(statuses) > position and statuses[position] not in {"WAITING", "RUNNING"}:
            break
        await asyncio.sleep(STEP_POLL_INTERVAL_SECONDS)
    raise AssertionError(f"The step at position {position} was not seen running; the steps read {statuses}")


async def _wait_for_branch_status(client: InfrahubClient, target: str, timeout_seconds: float) -> str | None:
    """Return the status of the branch once it is the target, or its last status when the deadline passes."""
    deadline = time.monotonic() + timeout_seconds
    status: str | None = None
    while time.monotonic() < deadline:
        branch = (await client.branch.all()).get(BRANCH_NAME)
        status = branch.status if branch is not None else None
        if status == target:
            break
        await asyncio.sleep(STATUS_POLL_INTERVAL_SECONDS)
    return status


async def _schema_hashes(client: InfrahubClient) -> dict[str, str | None]:
    """Return the hash of every kind of the schema of the default branch, read again from the server."""
    schema = await client.schema.all(branch=DEFAULT_BRANCH, refresh=True)
    return {kind: definition.hash for kind, definition in schema.items()}


async def _attribute_names(client: InfrahubClient, kind: str) -> list[str]:
    schema = await client.schema.get(kind=kind, branch=DEFAULT_BRANCH, refresh=True)
    return sorted(schema.attribute_names)


async def _device_count(client: InfrahubClient, query: str = DEVICES_QUERY) -> int:
    result = await client.execute_graphql(query=query, branch_name=DEFAULT_BRANCH)
    return result["TestingDevice"]["count"]


@dataclass(frozen=True)
class BranchBeforeItsMerge:
    name: str
    default_branch_schema_hashes: dict[str, str | None]
    """The hash of every kind of the default branch before the merge of the branch."""


class TestMergeStepKillRecovery(TestInfrahubDockerClient):
    """A worker that stops while a merge applies the third schema change of a branch, then the recovery of that merge.

    The tests run in the order written: each one starts from the state that the one before it left.
    """

    @pytest.fixture(scope="class")
    def infrahub_version(self) -> str:
        return "local"

    @pytest.fixture(scope="class")
    async def branch_with_three_schema_changes(self, client: InfrahubClient) -> BranchBeforeItsMerge:
        """A branch that changes the rack kind twice and then adds an attribute to the device kind, which holds many devices on the default branch."""
        await client.schema.wait_until_converged(branch=DEFAULT_BRANCH)
        response = await client.schema.load(
            schemas=[_schema_file("Rack", NAME), _schema_file("Device", NAME)],
            branch=DEFAULT_BRANCH,
            wait_until_converged=True,
        )
        assert response.errors == {}

        branch = await client.branch.create(branch_name=BRANCH_NAME)
        for schema_file in (
            _schema_file("Rack", NAME, HEIGHT),
            _schema_file("Rack", NAME, HEIGHT, POSITION),
            _schema_file("Device", NAME, ASSET_TAG),
        ):
            response = await client.schema.load(schemas=[schema_file], branch=branch.name, wait_until_converged=True)
            assert response.errors == {}
            assert response.schema_updated

        await client.schema.get(kind=DEVICE_KIND, branch=DEFAULT_BRANCH, refresh=True)
        batch = InfrahubBatch(max_concurrent_execution=DEVICE_CREATION_CONCURRENCY)
        for index in range(NBR_DEVICES):
            device = await client.create(kind=DEVICE_KIND, branch=DEFAULT_BRANCH, name=f"device-{index}")
            batch.add(task=device.save, node=device)
        async for _ in batch.execute():
            pass
        return BranchBeforeItsMerge(name=branch.name, default_branch_schema_hashes=await _schema_hashes(client))

    async def test_worker_that_stops_during_the_third_schema_change_of_a_merge_leaves_the_merge_failed(
        self,
        client: InfrahubClient,
        infrahub_compose: InfrahubDockerCompose,
        branch_with_three_schema_changes: BranchBeforeItsMerge,
    ) -> None:
        assert await _device_count(client) == NBR_DEVICES
        merge_task = asyncio.create_task(
            client.execute_graphql(
                query=BRANCH_MERGE_MUTATION,
                variables={"name": branch_with_three_schema_changes.name},
                branch_name=DEFAULT_BRANCH,
            )
        )
        try:
            await _wait_for_running_step(client, KILLED_STEP_POSITION)
            base_cmd = list(infrahub_compose.compose_command_property)
            infrahub_compose._run_command(cmd=[*base_cmd, "kill", "-s", "SIGKILL", "task-worker"])
            # A restarted worker has another identity, so the scan finds the holder of the merge lock gone.
            infrahub_compose.start_container("task-worker")
            status = await _wait_for_branch_status(client, "MERGE_FAILED", DETECTION_TIMEOUT_SECONDS)
        finally:
            merge_task.cancel()
            await asyncio.gather(merge_task, return_exceptions=True)

        assert status == "MERGE_FAILED"
        failed = await _merge_application(client)
        assert failed is not None
        assert (failed["status"], failed["error"], _step_statuses(failed)) == (
            "FAILED",
            "The worker that ran the merge stopped before the merge ended.",
            ["APPLIED", "APPLIED", "FAILED"],
        )

    async def test_recovery_of_the_failed_merge_gives_the_default_branch_its_state_before_the_merge(
        self,
        client: InfrahubClient,
        infrahub_compose: InfrahubDockerCompose,
        branch_with_three_schema_changes: BranchBeforeItsMerge,
    ) -> None:
        # The command reads its configuration from the environment of the server container, and exits with an error when the recovery fails.
        infrahub_compose.exec_in_container(
            command=["infrahub", "recover", "merge", "--yes"], service_name="infrahub-server"
        )

        assert await _wait_for_branch_status(client, "OPEN", STATUS_POLL_INTERVAL_SECONDS) == "OPEN"
        assert await _merge_application(client) == {
            "status": "ROLLED_BACK",
            "error": "The worker that ran the merge stopped before the merge ended.",
            "steps": {
                "edges": [
                    {
                        "node": {
                            "position": 0,
                            "direction": "BRANCH_ON_DEFAULT",
                            "status": "ROLLED_BACK",
                            "summary": "testingrack_height_add",
                        }
                    },
                    {
                        "node": {
                            "position": 1,
                            "direction": "BRANCH_ON_DEFAULT",
                            "status": "ROLLED_BACK",
                            "summary": "testingrack_position_add",
                        }
                    },
                    {
                        "node": {
                            "position": 2,
                            "direction": "BRANCH_ON_DEFAULT",
                            "status": "FAILED",
                            "summary": "testingdevice_asset_tag_add",
                        }
                    },
                ]
            },
        }
        assert await _attribute_names(client, RACK_KIND) == ["name"]
        assert await _attribute_names(client, DEVICE_KIND) == ["name"]
        assert await _schema_hashes(client) == branch_with_three_schema_changes.default_branch_schema_hashes
        assert await _device_count(client) == NBR_DEVICES
        rack = await client.create(kind=RACK_KIND, branch=DEFAULT_BRANCH, name="rack-after-recovery")
        await rack.save()

    async def test_recovered_branch_merges_its_three_schema_changes(
        self, client: InfrahubClient, branch_with_three_schema_changes: BranchBeforeItsMerge
    ) -> None:
        merged = await client.execute_graphql(
            query=BRANCH_MERGE_MUTATION,
            variables={"name": branch_with_three_schema_changes.name},
            branch_name=DEFAULT_BRANCH,
        )

        assert merged["BranchMerge"]["ok"] is True
        assert await _wait_for_branch_status(client, "MERGED", MERGED_TIMEOUT_SECONDS) == "MERGED"
        applied = await _merge_application(client)
        assert applied is not None
        assert (applied["status"], _step_statuses(applied)) == ("APPLIED", ["APPLIED", "APPLIED", "APPLIED"])
        assert await _attribute_names(client, RACK_KIND) == ["height", "name", "position"]
        assert await _attribute_names(client, DEVICE_KIND) == ["asset_tag", "name"]
        assert await _device_count(client, query=DEVICES_WITH_ASSET_TAG_QUERY) == NBR_DEVICES
