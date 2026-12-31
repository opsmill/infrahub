"""A data change that the diff of a pre-merge calculation does not hold sets `data_changed` of its result."""

from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.update_requester import BranchDiffUpdateRequester
from infrahub.core.initialization import create_branch
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_IMPACT_COUNT_CONCURRENCY
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus
from infrahub.core.schema_change.factory import (
    build_before_merge_calculation_runner,
    build_before_merge_data_change_reader,
    build_before_merge_result_repository,
    build_schema_change_history_reader,
)
from infrahub.core.schema_change.impact.migration_counter import MigrationImpactCounter
from infrahub.core.timestamp import Timestamp
from infrahub.dependencies.registry import get_component_registry
from infrahub.tasks.registry import WorkerBranchRegistryReloader
from tests.helpers.schema_load import SCHEMA_FILE_VERSION, load_schema_on_branch, store_default_branch_schema
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import EnrichedDiffRootMetadata
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

DEVICE = "InfraDevice"
DUPLICATE_NAME = "r1"
DEVICE_FILE = {
    "version": SCHEMA_FILE_VERSION,
    "nodes": [
        {
            "name": "Device",
            "namespace": "Infra",
            "include_in_menu": False,
            "attributes": [{"name": "name", "kind": "Text", "unique": True}],
        }
    ],
}


class DiffUpdaterFollowedByADataChange:
    """Updates the diff, then creates on the branch a device with a name that the default branch uses."""

    def __init__(self, coordinator: DiffCoordinator, db: InfrahubDatabase) -> None:
        self.coordinator = coordinator
        self.db = db
        self.diffs: list[EnrichedDiffRootMetadata] = []

    async def update_branch_diff(self, *, base_branch: Branch, diff_branch: Branch) -> EnrichedDiffRootMetadata:
        diff = await self.coordinator.update_branch_diff(base_branch=base_branch, diff_branch=diff_branch)
        self.diffs.append(diff)
        await create_and_save(db=self.db, branch=diff_branch, schema=DEVICE, name=DUPLICATE_NAME)
        return diff


async def test_data_change_after_the_diff_update_sets_data_changed(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    await store_default_branch_schema(db=db, default_branch=default_branch)
    await load_schema_on_branch(db=db, branch=default_branch, schema=SchemaRoot(**DEVICE_FILE))
    branch = await create_branch(branch_name="late-device", db=db)
    await create_and_save(db=db, branch=default_branch, schema=DEVICE, name=DUPLICATE_NAME)
    repository = build_before_merge_result_repository(db=db)
    runner = await build_before_merge_calculation_runner(
        db=db,
        source_branch=branch,
        destination_branch=default_branch,
        component_registry=get_component_registry(),
        registry_reloader=WorkerBranchRegistryReloader(db=db),
        migration_counter=MigrationImpactCounter(database=db, concurrency=SCHEMA_CHANGE_IMPACT_COUNT_CONCURRENCY),
    )
    diff_coordinator = runner.diff_update_requester.diff_coordinator
    assert isinstance(diff_coordinator, DiffCoordinator)
    diff_updater = DiffUpdaterFollowedByADataChange(coordinator=diff_coordinator, db=db)
    runner.diff_update_requester = BranchDiffUpdateRequester(diff_coordinator=diff_updater)
    impact_id = await repository.start(branch=branch.name, at=Timestamp(), user_id="user", expected_impact_id=None)
    assert impact_id is not None

    await runner.run(branch_name=branch.name, impact_id=impact_id)

    result = await repository.get(branch=branch.name)
    assert result is not None
    assert result.status is SchemaChangeImpactStatus.DONE
    validations = await build_schema_change_history_reader(db=db).list_impact_validations(
        impact_ids=[impact_id], limit=10, offset=0
    )
    assert validations[impact_id].count == 0
    (diff,) = diff_updater.diffs
    assert result.calculated_at == diff.to_time.to_string()
    data_changes = build_before_merge_data_change_reader(db=db, default_branch_name=default_branch.name)
    assert await data_changes.read(branch=branch.name, since=Timestamp(result.calculated_at)) is True
