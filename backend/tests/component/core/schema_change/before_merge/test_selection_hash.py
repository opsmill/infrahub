from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.model.path import BranchTrackingId, ConflictSelection
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.schema_change.before_merge.selection_hash import SchemaConflictSelectionReader
from infrahub.dependencies.registry import get_component_registry
from tests.component.core.merge.helpers import WIDGET_COLOR, WIDGET_KIND, WIDGET_NAME
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.schema_load import store_default_branch_schema, widget_file
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


@dataclass(frozen=True)
class Conflicts:
    branch: Branch
    default_branch: Branch
    repository: DiffRepository
    schema_conflict_ids: tuple[str, ...]
    data_conflict_id: str

    async def read_hash(self, db: InfrahubDatabase) -> str:
        selections = await SchemaConflictSelectionReader(db=db).read(branch=self.branch)
        return selections.hash(
            branch_schema=registry.schema.get_schema_branch(name=self.branch.name),
            default_branch_schema=registry.schema.get_schema_branch(name=self.default_branch.name),
        )


class TestSchemaConflictSelectionReader:
    @pytest.fixture(scope="class")
    async def conflicts(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Conflicts:
        default_branch = default_branch_scope_class
        await store_default_branch_schema(db=db, default_branch=default_branch)
        await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([WIDGET_NAME, WIDGET_COLOR]))
        widget = await create_and_save(db=db, branch=default_branch, schema=WIDGET_KIND, name="gear", color="blue")
        ancestor = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
        branch = await create_branch(db=db, branch_name="widget-conflicts")
        for side, color in ((default_branch, "red"), (branch, "green")):
            await load_schema_file(
                db=db,
                branch=side,
                schema_file=widget_file(
                    [
                        {**WIDGET_NAME, "label": f"Name in {side.name}"},
                        {**WIDGET_COLOR, "label": f"Color in {side.name}", "description": f"Painted {color}"},
                    ]
                ),
            )
            on_side = await NodeManager.get_one(db=db, branch=side, id=widget.id, raise_on_error=True)
            on_side.get_attribute(name="color").value = color
            await on_side.save(db=db)

        components = get_component_registry()
        coordinator = await components.get_component(DiffCoordinator, db=db, branch=branch)
        await coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)
        repository = await components.get_component(DiffRepository, db=db, branch=branch)
        selections = await SchemaConflictSelectionReader(db=db).read(branch=branch)
        resolutions = selections.resolve(ancestor_schema=ancestor)
        expected = [(item.element.name, item.property_name) for item in resolutions.resolutions]
        assert expected == [("color", "description"), ("color", "label"), ("name", "label")]
        schema_conflicts = {}
        data_conflicts = []
        elements = ancestor.get_schema_element_ids()
        async for path, conflict in repository.get_data_conflicts_for_diff(
            diff_branch_name=branch.name, tracking_id=BranchTrackingId(name=branch.name)
        ):
            if path.node_id == widget.id:
                data_conflicts.append(conflict.uuid)
            else:
                schema_conflicts[elements[path.node_id].field_name, path.field_name] = conflict.uuid
        assert schema_conflicts.keys() == set(expected)
        (data_conflict_id,) = data_conflicts
        return Conflicts(
            branch=branch,
            default_branch=default_branch,
            repository=repository,
            schema_conflict_ids=tuple(schema_conflicts.values()),
            data_conflict_id=data_conflict_id,
        )

    async def test_each_schema_conflict_and_selection_has_a_distinct_hash(
        self, db: InfrahubDatabase, conflicts: Conflicts
    ) -> None:
        unresolved = await conflicts.read_hash(db=db)
        hashes = {unresolved}
        for conflict_id in conflicts.schema_conflict_ids:
            for selection in (ConflictSelection.DIFF_BRANCH, ConflictSelection.BASE_BRANCH):
                await conflicts.repository.update_conflict_by_id(conflict_id=conflict_id, selection=selection)
                hashes.add(await conflicts.read_hash(db=db))
            await conflicts.repository.update_conflict_by_id(conflict_id=conflict_id, selection=None)
        assert len(hashes) == 7
        assert await conflicts.read_hash(db=db) == unresolved

    async def test_a_data_conflict_selection_leaves_the_hash_unchanged(
        self, db: InfrahubDatabase, conflicts: Conflicts
    ) -> None:
        before = await conflicts.read_hash(db=db)
        updated = await conflicts.repository.update_conflict_by_id(
            conflict_id=conflicts.data_conflict_id, selection=ConflictSelection.DIFF_BRANCH
        )
        assert updated.selected_branch is ConflictSelection.DIFF_BRANCH
        assert await conflicts.read_hash(db=db) == before
