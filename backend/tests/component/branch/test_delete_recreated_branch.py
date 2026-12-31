from uuid import uuid4

import pytest
from fast_depends import Provider
from prefect.client.orchestration import PrefectClient

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.data_deleter import BranchDataDeleter, BranchDeleteResult
from infrahub.core.branch.delete_coordinator import BranchDeleteOrchestrator
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.tasks import delete_branch
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.database import InfrahubDatabase
from infrahub.dependencies.registry import get_component_registry
from infrahub.exceptions import BranchNotFoundError
from infrahub.lock import InfrahubLockRegistry
from infrahub.workers.dependencies import build_database
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.log import FakeLogger
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.dependency_override import override_dependency

BRANCH_NAME = "recreated-branch"


async def _create_branch_with_person(db: InfrahubDatabase, person_name: str) -> Branch:
    branch = await create_branch(branch_name=BRANCH_NAME, db=db)
    person = await Node.init(schema="TestPerson", branch=branch, db=db)
    await person.new(name=person_name, height=175, db=db)
    await person.save(db=db)
    return branch


async def _get_person_names(db: InfrahubDatabase, branch: Branch) -> list[str]:
    persons = await NodeManager.query(schema="TestPerson", branch=branch, db=db)
    return [person.get_attribute("name").value for person in persons]


async def test_deletion_that_starts_after_the_branch_was_created_again_is_refused(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    dependency_provider: Provider,
    workflow_recorder: WorkflowRecorder,
    prefect_client: PrefectClient,
) -> None:
    """A deletion can wait in the queue while another one completes and a user creates the branch again."""
    requested = await _create_branch_with_person(db=db, person_name="Requested")
    await BranchDataDeleter(db=db, batch_size=5, schema_change_records=build_schema_change_repository(db=db)).delete(
        branch=requested
    )
    recreated = await _create_branch_with_person(db=db, person_name="Recreated")
    context = InfrahubContext.init(
        branch=default_branch, account=AccountSession(account_id=str(uuid4()), auth_type=AuthType.NONE)
    )

    with (
        override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider),  # noqa: ARG005
        pytest.raises(
            BranchNotFoundError,
            match=rf"^Branch: {BRANCH_NAME} was already deleted, and another branch now has the same name\.$",
        ),
    ):
        await delete_branch(branch=BRANCH_NAME, context=context, branch_id=str(requested.uuid))

    stored = await Branch.get_by_name(db=db, name=BRANCH_NAME)
    assert (stored.uuid, stored.status) == (recreated.uuid, BranchStatus.OPEN)
    assert await _get_person_names(db=db, branch=recreated) == ["Recreated"]
    assert workflow_recorder.submit_calls == []


async def test_deletion_that_loaded_the_branch_before_another_one_completed_keeps_the_new_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    car_person_schema: SchemaBranch,
) -> None:
    requested = await _create_branch_with_person(db=db, person_name="Requested")
    requested.status = BranchStatus.DELETING
    await requested.save(db=db)
    loaded_by_second_deletion = await Branch.get_by_name(db=db, name=BRANCH_NAME, ignore_deleting=False)
    deleter = BranchDataDeleter(db=db, batch_size=5, schema_change_records=build_schema_change_repository(db=db))
    await deleter.delete(branch=requested)
    recreated = await _create_branch_with_person(db=db, person_name="Recreated")
    component_registry = get_component_registry()
    diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=recreated)
    diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=recreated)
    diff = await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=recreated)
    orchestrator = BranchDeleteOrchestrator(
        data_deleter=deleter,
        diff_freezer=diff_repository,
        lock_registry=InfrahubLockRegistry(local_only=True),
        event_service=MemoryInfrahubEvent(),
        workflow=WorkflowRecorder(),
        log=FakeLogger(),
        global_branch=registry.get_global_branch(),
        delete_git_branch_after_merge=False,
    )
    context = InfrahubContext.init(
        branch=default_branch, account=AccountSession(account_id=str(uuid4()), auth_type=AuthType.NONE)
    )

    result = await orchestrator.delete(branch=loaded_by_second_deletion, context=context)

    assert result == BranchDeleteResult(branch_deleted=False, edges_removed=0)
    assert await _get_person_names(db=db, branch=recreated) == ["Recreated"]
    [stored_diff] = await diff_repository.get_roots_metadata(diff_ids=[diff.uuid])
    assert (stored_diff.is_frozen, stored_diff.tracking_id) == (False, diff.tracking_id)
