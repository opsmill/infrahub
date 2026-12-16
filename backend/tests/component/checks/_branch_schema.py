"""Shared helper for tests that need a branch whose schema predates the check instance kind."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from infrahub.core.constants import InfrahubKind
from infrahub.core.registry import registry

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase


@asynccontextmanager
async def schema_without_check_instances(db: InfrahubDatabase, branch: Branch) -> AsyncGenerator[None]:
    """Give the branch the core schema as it was before the check instance kind was added, and restore it on exit."""
    original = registry.schema.get_schema_branch(name=branch.name)
    schema_branch = original.duplicate()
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
    try:
        yield
    finally:
        registry.schema.set_schema_branch(name=branch.name, schema=original)
        branch.update_schema_hash()
        await branch.save(db=db)
