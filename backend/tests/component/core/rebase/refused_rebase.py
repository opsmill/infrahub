"""Helpers for the tests of a rebase that is refused, and of the changes with which a user makes Infrahub accept it."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
from infrahub.core.schema_change.factory import build_rebase_application_repository
from infrahub.dependencies.registry import get_component_registry
from infrahub.exceptions import RebaseRefusedError
from tests.component.core.agnostic_retirement.support import rebase_branch
from tests.helpers.branch_state import read_branch_state
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, renamed_attribute, schema_file

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import ConflictSelection
    from infrahub.database import InfrahubDatabase

SCHEMA_CHANGE_PREFIX = re.compile(r"^Schema change '.+' \(version \d+\): ")


@dataclass(frozen=True)
class BranchEditor:
    """Changes the schema and the nodes of one branch, as a user does. A kind is given by its name in the `Testing` namespace."""

    db: InfrahubDatabase
    branch: Branch

    async def load(self, *nodes: dict[str, Any], generics: Sequence[dict[str, Any]] = ()) -> None:
        """Load one schema file, which gives one schema change."""
        await load_schema_on_branch(
            db=self.db, branch=self.branch, schema=SchemaRoot(**schema_file(*nodes, generics=generics))
        )

    def renamed_attribute(self, name: str, attribute: dict[str, Any], new_name: str) -> dict[str, Any]:
        """Return the definition that renames an attribute of a kind."""
        renamed = renamed_attribute(branch=self.branch, kind=f"Testing{name}", attribute=attribute, new_name=new_name)
        return kind_definition(name, attributes=[renamed])

    def renamed_relationship(self, name: str, relationship: dict[str, Any], new_name: str) -> dict[str, Any]:
        """Return the definition that renames a relationship of a kind."""
        schema = registry.schema.get_schema_branch(name=self.branch.name).get(name=f"Testing{name}", duplicate=False)
        relationship_id = schema.get_relationship(relationship["name"]).get_id()
        return kind_definition(name, relationships=[{**relationship, "id": relationship_id, "name": new_name}])

    def renamed_kind(self, name: str, new_name: str) -> dict[str, Any]:
        """Return the definition that renames a kind."""
        schema = registry.schema.get_schema_branch(name=self.branch.name).get(name=f"Testing{name}", duplicate=False)
        return {"id": schema.get_id(), "name": new_name, "namespace": "Testing"}

    async def set_value(self, node_id: str, name: str, value: Any) -> None:
        node = await NodeManager.get_one(db=self.db, branch=self.branch, id=node_id, raise_on_error=True)
        node.get_attribute(name).value = value
        await node.save(db=self.db)

    async def read_value(self, node_id: str, name: str) -> Any:
        node = await NodeManager.get_one(db=self.db, branch=self.branch, id=node_id, raise_on_error=True)
        return node.get_attribute(name).value

    async def set_peers(self, node_id: str, name: str, peer_ids: Sequence[str]) -> None:
        node = await NodeManager.get_one(db=self.db, branch=self.branch, id=node_id, raise_on_error=True)
        await node.get_relationship(name).update(db=self.db, data=list(peer_ids))
        await node.save(db=self.db)

    async def read_peers(self, node_id: str, name: str) -> list[str]:
        node = await NodeManager.get_one(db=self.db, branch=self.branch, id=node_id, raise_on_error=True)
        return sorted(await node.get_relationship(name).get_peers(db=self.db))

    async def delete(self, node_id: str) -> None:
        node = await NodeManager.get_one(db=self.db, branch=self.branch, id=node_id, raise_on_error=True)
        await node.delete(db=self.db)


async def select_conflicts(
    db: InfrahubDatabase, default_branch: Branch, branch: Branch, selection: ConflictSelection | None
) -> list[str]:
    """Update the diff of the branch, select a side for each of its conflicts, and return the path of each one.

    Args:
        selection: The side to select, or none to select no side.

    """
    component_registry = get_component_registry()
    diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
    diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=branch)
    diff = await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)
    conflicts = [
        (path, conflict)
        async for path, conflict in diff_repository.get_all_conflicts_for_diff(
            diff_branch_name=branch.name, diff_id=diff.uuid
        )
    ]
    if selection is not None:
        for _, conflict in conflicts:
            await diff_repository.update_conflict_by_id(conflict_id=conflict.uuid, selection=selection)
    return sorted(path for path, _ in conflicts)


async def rebase_and_read_refusal(
    db: InfrahubDatabase, default_branch: Branch, branch_name: str, dependency_provider: Provider
) -> str:
    """Rebase a branch whose rebase is refused, and return the text of the refusal.

    The branch keeps its data, its schema, its `branched_from` and its status, and the stored application of the rebase
    reads `refused` with the text that the rebase raised.
    """
    before = await read_branch_state(db=db, branch_name=branch_name)
    registry_hash_before = registry.schema.get_schema_branch(name=branch_name).get_hash()

    with pytest.raises(RebaseRefusedError) as exc_info:
        await rebase_branch(
            db=db,
            default_branch=default_branch,
            branch=registry.get_branch_from_registry(branch=branch_name),
            dependency_provider=dependency_provider,
        )

    assert await read_branch_state(db=db, branch_name=branch_name) == before
    assert registry.schema.get_schema_branch(name=branch_name).get_hash() == registry_hash_before
    application = await build_rebase_application_repository(db=db).get_latest_merge_application(branch=branch_name)
    assert application is not None
    assert (application.application.status, application.application.error) == (
        SchemaChangeApplicationStatus.REFUSED,
        exc_info.value.message,
    )
    return exc_info.value.message


def sentences_of_refusal(refusal: str) -> set[str]:
    """Return each line of a refusal, without the name of the schema change that it starts with."""
    return {SCHEMA_CHANGE_PREFIX.sub("", line) for line in refusal.split("\n")}
