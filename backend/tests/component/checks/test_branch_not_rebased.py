from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.checks.branch_schema import branch_has_check_instances
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


async def _load_schema_without_check_instances(db: InfrahubDatabase, branch: Branch) -> None:
    """Give the branch the core schema as it was before the check instance kind was added."""
    schema_branch = registry.schema.get_schema_branch(name=branch.name).duplicate()
    schema_branch.delete(name=InfrahubKind.CHECKINSTANCE)
    check_definition = schema_branch.get_node(name=InfrahubKind.CHECKDEFINITION)
    check_definition.relationships = [
        relationship for relationship in check_definition.relationships if relationship.name != "instances"
    ]
    schema_branch.set(name=InfrahubKind.CHECKDEFINITION, schema=check_definition)
    task_target = schema_branch.get_generic(name=InfrahubKind.TASKTARGET)
    task_target.used_by = [kind for kind in task_target.used_by if kind != InfrahubKind.CHECKINSTANCE]
    schema_branch.set(name=InfrahubKind.TASKTARGET, schema=task_target)
    schema_branch.process()
    registry.schema.set_schema_branch(name=branch.name, schema=schema_branch)
    branch.update_schema_hash()
    await branch.save(db=db)


async def _reload_schema_after_rebase(db: InfrahubDatabase, branch: Branch, default_branch: Branch) -> None:
    """Rebase the branch and register the schema the rebase reloads, which is the default branch schema here."""
    await branch.rebase(db=db)
    registry.schema.set_schema_branch(
        name=branch.name, schema=registry.schema.get_schema_branch(name=default_branch.name).duplicate()
    )
    branch.update_schema_hash()
    await branch.save(db=db)


async def test_a_branch_with_the_schema_from_before_the_update_has_no_check_instances(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    branch = await create_branch(db=db, branch_name="not-rebased")
    await _load_schema_without_check_instances(db=db, branch=branch)

    assert branch.schema_differs_from_default_branch is True
    assert await branch_has_check_instances(db=db, branch_name=branch.name) is False
    assert await branch_has_check_instances(db=db, branch_name=default_branch.name) is True


async def test_a_rebased_branch_has_check_instances(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    branch = await create_branch(db=db, branch_name="rebased")
    await _load_schema_without_check_instances(db=db, branch=branch)
    assert await branch_has_check_instances(db=db, branch_name=branch.name) is False

    await _reload_schema_after_rebase(db=db, branch=branch, default_branch=default_branch)

    assert branch.schema_differs_from_default_branch is False
    assert await branch_has_check_instances(db=db, branch_name=branch.name) is True


async def test_a_branch_this_process_has_not_loaded_is_loaded_before_the_check(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    branch = await create_branch(db=db, branch_name="not-loaded")
    del registry.branch[branch.name]
    registry.schema.purge_inactive_branches(active_branches=[default_branch.name])
    assert registry.schema.has_schema_branch(name=branch.name) is False

    assert await branch_has_check_instances(db=db, branch_name=branch.name) is True
    assert registry.schema.has_schema_branch(name=branch.name) is True
