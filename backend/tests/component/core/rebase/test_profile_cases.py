"""The rebase of a branch that changed a profile value whose attribute a schema change of the default branch removed.

Each case uses a profile and a branch of its own, after the same schema changes of the default branch.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.model.path import ConflictSelection
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.database.validation import verify_graph
from infrahub.dependencies.registry import get_component_registry
from infrahub.exceptions import ValidationError
from tests.component.core.agnostic_retirement.support import rebase_branch
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.branch_state import read_branch_state
from tests.helpers.schema_load import kind_definition, schema_file, store_default_branch_schema
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

NAME: dict[str, Any] = {"name": "name", "kind": "Text"}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
READ_ONLY_PROFILE_KIND = "ProfileTestingLocked"
UNIQUE_PROFILE_KIND = "ProfileTestingPaired"


@dataclass(frozen=True)
class ProfileCase:
    name: str
    profile_kind: str
    selection: ConflictSelection | None
    """The side that the user selects for the conflict before the rebase, or None when they select no side."""


PROFILE_CASES = [
    ProfileCase(name="read-only-no-selection", profile_kind=READ_ONLY_PROFILE_KIND, selection=None),
    ProfileCase(
        name="read-only-branch-selected",
        profile_kind=READ_ONLY_PROFILE_KIND,
        selection=ConflictSelection.DIFF_BRANCH,
    ),
    ProfileCase(name="uniqueness-no-selection", profile_kind=UNIQUE_PROFILE_KIND, selection=None),
    ProfileCase(
        name="uniqueness-branch-selected",
        profile_kind=UNIQUE_PROFILE_KIND,
        selection=ConflictSelection.DIFF_BRANCH,
    ),
]


@dataclass(frozen=True)
class ChangedProfile:
    """A profile whose `color` its branch changed from `blue` to `red`, before the default branch removed `color` from it."""

    branch: Branch
    profile_id: str


async def _select_conflicts(
    db: InfrahubDatabase, default_branch: Branch, branch: Branch, selection: ConflictSelection | None
) -> list[str]:
    """Update the diff of the branch, select a side for each of its conflicts, and return the path of each one."""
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
    return [path for path, _ in conflicts]


class TestChangedProfileValueOfARemovedAttribute:
    @pytest.fixture(scope="class")
    async def changed_profiles(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> dict[str, ChangedProfile]:
        """One changed profile for each case, by the name of the case.

        The default branch then sets the attribute of one kind to read-only, and names the attribute of the other kind in
        a uniqueness constraint. A profile holds neither of these attributes.
        """
        default_branch = default_branch_scope_class
        await store_default_branch_schema(db=db, default_branch=default_branch)
        await load_schema_file(
            db=db,
            branch=default_branch,
            schema_file=schema_file(
                kind_definition("Locked", attributes=[NAME, COLOR]), kind_definition("Paired", attributes=[NAME, COLOR])
            ),
        )
        changed_profiles: dict[str, ChangedProfile] = {}
        for case in PROFILE_CASES:
            profile = await create_and_save(
                db=db, branch=default_branch, schema=case.profile_kind, profile_name=case.name, color="blue"
            )
            branch = await create_branch(branch_name=case.name, db=db)
            on_branch = await NodeManager.get_one(db=db, id=profile.id, branch=branch, raise_on_error=True)
            on_branch.get_attribute("color").value = "red"
            await on_branch.save(db=db)
            changed_profiles[case.name] = ChangedProfile(branch=branch, profile_id=profile.id)
        await load_schema_file(
            db=db,
            branch=default_branch,
            schema_file=schema_file(
                kind_definition("Locked", attributes=[NAME, {**COLOR, "read_only": True}]),
                kind_definition(
                    "Paired", attributes=[NAME, COLOR], uniqueness_constraints=[["color__value", "name__value"]]
                ),
            ),
        )
        schema = registry.schema.get_schema_branch(name=default_branch.name)
        for profile_kind in (READ_ONLY_PROFILE_KIND, UNIQUE_PROFILE_KIND):
            assert "color" not in schema.get(name=profile_kind, duplicate=False).attribute_names
        return changed_profiles

    @pytest.mark.parametrize("case", PROFILE_CASES, ids=lambda case: case.name)
    async def test_rebase_is_refused_for_the_conflict_on_the_value(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dependency_provider: Provider,
        changed_profiles: dict[str, ChangedProfile],
        case: ProfileCase,
    ) -> None:
        changed = changed_profiles[case.name]
        conflict_path = f"data/{changed.profile_id}/color/value"
        conflict_paths = await _select_conflicts(
            db=db, default_branch=default_branch_scope_class, branch=changed.branch, selection=case.selection
        )
        assert conflict_paths == [conflict_path]
        before = await read_branch_state(db=db, branch_name=changed.branch.name)
        assert before.status is BranchStatus.OPEN

        expected_message = (
            f"Branch {changed.branch.name} contains conflicts with the default branch that must be addressed before"
            f" rebasing. Update the data so that both branches agree on these conflicts: {conflict_path}."
        )
        with pytest.raises(ValidationError, match=f"^{re.escape(expected_message)}$"):
            await rebase_branch(
                db=db,
                default_branch=default_branch_scope_class,
                branch=changed.branch,
                dependency_provider=dependency_provider,
            )

        assert await read_branch_state(db=db, branch_name=changed.branch.name) == before
        profile = await NodeManager.get_one(
            db=db, id=changed.profile_id, branch=changed.branch.name, raise_on_error=True
        )
        assert profile.get_attribute("color").value == "red"
        await verify_graph(db=db)
