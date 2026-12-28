from uuid import uuid4

import pytest
from fast_depends import Provider
from prefect.client.orchestration import PrefectClient

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.data_deleter import BranchDataDeleter, BranchDeleteResult
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.tasks import delete_branch
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import BranchNotFoundError
from infrahub.workers.dependencies import build_database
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
    await BranchDataDeleter(db=db, batch_size=5).delete(branch=requested)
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
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    requested = await _create_branch_with_person(db=db, person_name="Requested")
    requested.status = BranchStatus.DELETING
    await requested.save(db=db)
    loaded_by_second_deletion = await Branch.get_by_name(db=db, name=BRANCH_NAME, ignore_deleting=False)
    deleter = BranchDataDeleter(db=db, batch_size=5)
    await deleter.delete(branch=requested)
    recreated = await _create_branch_with_person(db=db, person_name="Recreated")

    result = await deleter.delete(branch=loaded_by_second_deletion)

    assert result == BranchDeleteResult(branch_deleted=False, edges_removed=0)
    assert await _get_person_names(db=db, branch=recreated) == ["Recreated"]


async def test_deletion_left_unfinished_keeps_the_data_of_a_live_branch_with_the_same_name(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    """Earlier releases could store both branches, and their data cannot be told apart."""
    unfinished = await create_branch(branch_name=BRANCH_NAME, db=db)
    unfinished.status = BranchStatus.DELETING
    await unfinished.save(db=db)
    live = await _create_branch_with_person(db=db, person_name="Live")

    result = await BranchDataDeleter(db=db, batch_size=5).delete(branch=unfinished)

    assert result == BranchDeleteResult(branch_deleted=True, edges_removed=0)
    assert await _get_person_names(db=db, branch=live) == ["Live"]
    stored = await Branch.get_by_name(db=db, name=BRANCH_NAME, ignore_deleting=False)
    assert (stored.uuid, stored.status) == (live.uuid, BranchStatus.OPEN)


async def test_deletion_of_a_live_branch_also_removes_a_deletion_left_unfinished_with_the_same_name(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    """Nothing is left of the data under the name, so the name has to be free as well."""
    unfinished = await create_branch(branch_name=BRANCH_NAME, db=db)
    unfinished.status = BranchStatus.DELETING
    await unfinished.save(db=db)
    other = await create_branch(branch_name="other-branch", db=db)
    other.status = BranchStatus.DELETING
    await other.save(db=db)
    live = await _create_branch_with_person(db=db, person_name="Live")

    result = await BranchDataDeleter(db=db, batch_size=5).delete(branch=live)

    assert result.branch_deleted is True
    with pytest.raises(BranchNotFoundError, match=rf"^Branch: {BRANCH_NAME} not found\.$"):
        await Branch.get_by_name(db=db, name=BRANCH_NAME, ignore_deleting=False)
    assert (await Branch.get_by_name(db=db, name=other.name, ignore_deleting=False)).uuid == other.uuid
