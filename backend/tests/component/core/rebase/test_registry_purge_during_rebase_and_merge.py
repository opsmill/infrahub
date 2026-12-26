"""A rebase and a merge in a process where a refresh purges the schema registry between their queries."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.database.validation import verify_graph
from tests.component.core.merge.helpers import merge_with_the_components_of_a_merge
from tests.component.core.rebase.changes_on_both_sides import (
    OWNERS_AFTER_A_REBASE,
    WIDGET_KIND,
    ChangesOnBothSides,
    assert_widgets_hold_the_values_of_both_sides,
    change_both_sides,
)
from tests.component.core.rebase.helpers import USER_ID, build_context, build_orchestrator
from tests.helpers.registry_purging_database import RegistryPurgingDatabase
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, schema_file
from tests.helpers.stored_attributes import read_stored_attribute_values

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder

GRADE: dict[str, Any] = {"name": "grade", "kind": "Text", "optional": True, "default_value": "standard"}


class TestRegistryPurgeBetweenQueries:
    """The rebase of a branch, then a schema change on the default branch and the merge of the rebased branch."""

    @pytest.fixture(scope="class")
    async def changes(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_schema_db_scope_class: None
    ) -> ChangesOnBothSides:
        changes = await change_both_sides(
            db=db, default_branch=default_branch_scope_class, branch_name="purged-between-queries"
        )
        # The default branch renamed the color, so a step of the rebase writes another path to the stored schema.
        await load_schema_on_branch(
            db=db,
            branch=changes.branch,
            schema=SchemaRoot(
                **schema_file(
                    kind_definition("Widget", attributes=[], human_friendly_id=["name__value", "color__value"])
                )
            ),
        )
        return changes

    async def test_rebase_applies_the_schema_changes_of_both_sides(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changes: ChangesOnBothSides,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        branch = await Branch.get_by_name(db=db, name=changes.branch.name)
        orchestrator = await build_orchestrator(
            db=RegistryPurgingDatabase.from_db(db),
            default_branch=default_branch_scope_class,
            branch=branch,
            cache=memory_cache,
        )

        await orchestrator.rebase(context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID)

        rebased_branch = await Branch.get_by_name(db=db, name=branch.name)
        assert rebased_branch.status is BranchStatus.OPEN
        widget = registry.schema.get(name=WIDGET_KIND, branch=rebased_branch, duplicate=False)
        assert widget.human_friendly_id == ["name__value", "paint__value"]
        await assert_widgets_hold_the_values_of_both_sides(
            db=db, branch=rebased_branch, widget_ids=changes.widget_ids, owners=OWNERS_AFTER_A_REBASE
        )
        await verify_graph(db=db)

    async def test_merge_applies_the_schema_changes_of_both_sides(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changes: ChangesOnBothSides,
        dependency_provider: Provider,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        """The merge of the branch that the test before it rebased."""
        await load_schema_on_branch(
            db=db,
            branch=default_branch_scope_class,
            schema=SchemaRoot(**schema_file(kind_definition("Widget", attributes=[GRADE]))),
        )

        await merge_with_the_components_of_a_merge(
            db=RegistryPurgingDatabase.from_db(db),
            branch=changes.branch,
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        assert (await Branch.get_by_name(db=db, name=changes.branch.name)).status is BranchStatus.MERGED
        values = await read_stored_attribute_values(
            db=db, branch=default_branch_scope_class, node_ids=list(changes.widget_ids.values())
        )
        assert {name: values[widget_id] for name, widget_id in changes.widget_ids.items()} == {
            name: {
                "name": [name],
                "owner": [owner],
                "paint": ["red"],
                "size": [3],
                "weight": [7],
                "grade": ["standard"],
            }
            for name, owner in OWNERS_AFTER_A_REBASE.items()
        }
        await verify_graph(db=db)
