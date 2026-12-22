"""Check instances stay on their branch through a merge, and import-computed check definition values do not conflict."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.protocols import CoreCheckDefinition, CoreCheckInstance, CoreRepository
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph

from ..get_one_node import get_one_diff_node
from .conftest import get_diff_coordinator, get_diff_merger

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.diff.repository.repository import DiffRepository
    from infrahub.database import InfrahubDatabase


async def _create_check_definition(db: InfrahubDatabase, branch: Branch, **values: Any) -> CoreCheckDefinition:
    repository = await Node.init(db=db, schema=CoreRepository, branch=branch)
    await repository.new(db=db, name="checks-repo", location="git@github.com:user/checks-repo.git", commit="aaaaaaa")
    await repository.save(db=db)
    definition = await Node.init(db=db, schema=CoreCheckDefinition, branch=branch)
    await definition.new(
        db=db,
        name="inventory",
        file_path="checks/inventory.py",
        class_name="InventoryCheck",
        repository=repository,
        **values,
    )
    await definition.save(db=db)
    return definition


async def _create_check_instance(
    db: InfrahubDatabase,
    branch: Branch,
    definition: CoreCheckDefinition,
    member: Node,
    member_name: str,
    conclusion: str,
    message: str,
) -> CoreCheckInstance:
    instance = await Node.init(db=db, schema=CoreCheckInstance, branch=branch)
    await instance.new(
        db=db,
        name=f"inventory: {member_name}",
        definition=definition,
        object=member,
        conclusion=conclusion,
        severity="info",
        message=message,
    )
    await instance.save(db=db)
    return instance


async def _update_check_instance(
    db: InfrahubDatabase, branch: Branch, instance_id: str, conclusion: str, message: str
) -> None:
    instance = await NodeManager.get_one_by_id_or_default_filter(
        db=db, id=instance_id, kind=CoreCheckInstance, branch=branch
    )
    instance.get_attribute(name="conclusion").value = conclusion
    instance.message.value = message
    await instance.save(db=db)


async def _read_check_instance(db: InfrahubDatabase, branch: Branch, instance_id: str) -> tuple[str, str | None] | None:
    instance = await NodeManager.get_one(db=db, id=instance_id, kind=CoreCheckInstance, branch=branch)
    if instance is None:
        return None
    return instance.conclusion.value.value, instance.message.value


async def test_check_instances_are_not_merged_and_do_not_conflict(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
    person_john_main: Node,
    person_jane_main: Node,
) -> None:
    definition = await _create_check_definition(db=db, branch=default_branch)
    john_instance = await _create_check_instance(
        db=db,
        branch=default_branch,
        definition=definition,
        member=person_john_main,
        member_name="John",
        conclusion="success",
        message="run before the branch",
    )
    branch = await create_branch(db=db, branch_name="check-instance-branch")

    await _update_check_instance(
        db=db, branch=branch, instance_id=john_instance.id, conclusion="failure", message="run on the branch"
    )
    await _update_check_instance(
        db=db, branch=default_branch, instance_id=john_instance.id, conclusion="success", message="run on main"
    )
    jane_on_branch = await _create_check_instance(
        db=db,
        branch=branch,
        definition=definition,
        member=person_jane_main,
        member_name="Jane",
        conclusion="failure",
        message="first run on the branch",
    )
    jane_on_main = await _create_check_instance(
        db=db,
        branch=default_branch,
        definition=definition,
        member=person_jane_main,
        member_name="Jane",
        conclusion="success",
        message="first run on main",
    )
    await _update_check_instance(
        db=db, branch=branch, instance_id=jane_on_branch.id, conclusion="success", message="second run on the branch"
    )
    await _update_check_instance(
        db=db, branch=default_branch, instance_id=jane_on_main.id, conclusion="failure", message="second run on main"
    )
    assert await _read_check_instance(db=db, branch=default_branch, instance_id=jane_on_branch.id) is None

    coordinator = await get_diff_coordinator(db=db, branch=branch)
    diff_metadata = await coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)
    enriched_diff = await diff_repository.get_one(
        diff_branch_name=diff_metadata.diff_branch_name, diff_id=diff_metadata.uuid
    )

    assert {node.uuid for node in enriched_diff.nodes} == set()
    assert enriched_diff.get_all_conflicts() == {}

    merger = await get_diff_merger(db=db, branch=branch)
    await merger.merge_graph(at=Timestamp())

    assert await _read_check_instance(db=db, branch=default_branch, instance_id=john_instance.id) == (
        "success",
        "run on main",
    )
    assert await _read_check_instance(db=db, branch=default_branch, instance_id=jane_on_main.id) == (
        "failure",
        "second run on main",
    )
    assert await _read_check_instance(db=db, branch=default_branch, instance_id=jane_on_branch.id) is None
    assert await _read_check_instance(db=db, branch=branch, instance_id=john_instance.id) == (
        "failure",
        "run on the branch",
    )
    assert await _read_check_instance(db=db, branch=branch, instance_id=jane_on_branch.id) == (
        "success",
        "second run on the branch",
    )
    await verify_graph(db=db)


async def test_check_definition_fingerprint_does_not_conflict_while_dependencies_do(
    db: InfrahubDatabase,
    default_branch: Branch,
    diff_repository: DiffRepository,
) -> None:
    definition = await _create_check_definition(
        db=db,
        branch=default_branch,
        fingerprint="fingerprint-before-the-branch",
        dependencies=["checks/inventory.py"],
        dependencies_complete=True,
    )
    branch = await create_branch(db=db, branch_name="check-definition-branch")

    on_branch = await NodeManager.get_one_by_id_or_default_filter(
        db=db, id=definition.id, kind=CoreCheckDefinition, branch=branch
    )
    on_branch.fingerprint.value = "fingerprint-of-the-branch-commit"
    on_branch.dependencies.value = ["checks/inventory.py", "checks/branch_helpers.py"]
    await on_branch.save(db=db)
    on_main = await NodeManager.get_one_by_id_or_default_filter(
        db=db, id=definition.id, kind=CoreCheckDefinition, branch=default_branch
    )
    on_main.fingerprint.value = "fingerprint-of-the-main-commit"
    on_main.dependencies.value = ["checks/inventory.py", "checks/main_helpers.py"]
    await on_main.save(db=db)

    coordinator = await get_diff_coordinator(db=db, branch=branch)
    diff_metadata = await coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)
    enriched_diff = await diff_repository.get_one(
        diff_branch_name=diff_metadata.diff_branch_name, diff_id=diff_metadata.uuid
    )

    diff_definition = get_one_diff_node(diff_root=enriched_diff, node_uuid=definition.id)
    assert {attribute.name for attribute in diff_definition.attributes} == {"fingerprint", "dependencies"}
    assert {attribute.name for attribute in diff_definition.attributes if attribute.get_all_conflicts()} == {
        "dependencies"
    }
