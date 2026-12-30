from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.exceptions import GraphQLError

from infrahub.branch.status_checker import MERGE_RECOVERY_REQUIRED_MESSAGE
from infrahub.core import registry
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.merge.failure_identifier import scan_for_failed_merges
from infrahub.core.merge.write_blocker import MergeProtection, MergeProtectionState, MergeWriteBlocker
from tests.helpers.schema import CAR_SCHEMA, load_schema
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices
    from tests.adapters.message_bus import BusSimulator


def _assert_recovery_error(error: GraphQLError, *, branch_name: str, merging_branch: str) -> None:
    """Assert the full MERGE_RECOVERY_REQUIRED error contract (message, code, http_status, data)."""
    first = error.errors[0]
    assert first["message"] == MERGE_RECOVERY_REQUIRED_MESSAGE
    extensions = first["extensions"]
    assert extensions["code"] == "MERGE_RECOVERY_REQUIRED"
    assert extensions["http_status"] == 423
    assert extensions["data"] == {"branch_name": branch_name, "merging_branch": merging_branch}


class TestFailedMergeProtection(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def initial_dataset(
        self,
        db: InfrahubDatabase,
        initialize_registry: None,
        client: InfrahubClient,
        bus_simulator: BusSimulator,
        prefect_test_fixture: None,
    ) -> None:
        await load_schema(db, schema=CAR_SCHEMA)

    @pytest.fixture
    async def unrelated_branch(self, initial_dataset: None, client: InfrahubClient) -> str:
        """A branch created before the merge fails, because a failed merge refuses the creation of a branch."""
        name = "failed_merge_unrelated"
        await client.branch.create(branch_name=name)
        return name

    @pytest.fixture
    async def failed_merge_source(
        self,
        initial_dataset: None,
        unrelated_branch: str,
        client: InfrahubClient,
        db: InfrahubDatabase,
        service: InfrahubServices,
    ) -> AsyncGenerator[str]:
        """A source branch flipped to MERGE_FAILED with the write-protection key held.

        Simulates detection having marked a dead merge; resets the branch to OPEN and clears the key
        on teardown so the class-shared app is left clean.
        """
        source_name = "failed_merge_source"
        await client.branch.create(branch_name=source_name)

        backend_branch = registry.branch[source_name]
        backend_branch.status = BranchStatus.MERGE_FAILED
        await backend_branch.save(db=db)
        merge_write_blocker = MergeWriteBlocker(cache=service.cache)
        await merge_write_blocker.set(branch=source_name, state=MergeProtectionState.MERGE_FAILED)

        yield source_name

        await merge_write_blocker.delete()
        backend_branch.status = BranchStatus.OPEN
        await backend_branch.save(db=db)

    async def test_failed_merge_blocks_with_recovery_code(
        self,
        failed_merge_source: str,
        unrelated_branch: str,
        client: InfrahubClient,
        db: InfrahubDatabase,
        service: InfrahubServices,
    ) -> None:
        source_name = failed_merge_source
        merge_write_blocker = MergeWriteBlocker(cache=service.cache)

        # Target gate: the default branch is rejected with the recovery code, not the transient one.
        default_node = await client.create(kind="TestingPerson", name="failed target gate", branch="main")
        with pytest.raises(GraphQLError) as default_exc:
            await default_node.save()
        _assert_recovery_error(default_exc.value, branch_name="main", merging_branch=source_name)

        # Source gate: the failed source branch is also blocked with the recovery code.
        source_node = await client.create(kind="TestingPerson", name="failed source gate", branch=source_name)
        with pytest.raises(GraphQLError) as source_exc:
            await source_node.save()
        _assert_recovery_error(source_exc.value, branch_name=source_name, merging_branch=source_name)

        # An unrelated branch stays writable.
        unrelated_node = await client.create(kind="TestingPerson", name="failed unrelated", branch=unrelated_branch)
        await unrelated_node.save()

        # A branch cannot be created until the failed merge is recovered.
        with pytest.raises(GraphQLError) as create_exc:
            await client.branch.create(branch_name="failed_merge_created_after")
        _assert_recovery_error(create_exc.value, branch_name="failed_merge_created_after", merging_branch=source_name)

        # Protection survives a restart/cache flush: a scan restores the key from the durable
        # MERGE_FAILED status, and the default branch stays blocked with the recovery code.
        await merge_write_blocker.delete()
        await scan_for_failed_merges(db=db, service=service)
        assert await merge_write_blocker.get() == MergeProtection(
            branch=source_name, state=MergeProtectionState.MERGE_FAILED
        )

        after_restart = await client.create(kind="TestingPerson", name="after restart", branch="main")
        with pytest.raises(GraphQLError) as restart_exc:
            await after_restart.save()
        _assert_recovery_error(restart_exc.value, branch_name="main", merging_branch=source_name)
