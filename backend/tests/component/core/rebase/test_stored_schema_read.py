"""The read of the stored schema of a branch whose own path names an attribute that the default branch renamed."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.constants import StoredSchemaProcessing
from infrahub.database.validation import verify_graph
from tests.helpers.branch_rebase import rebase_branch_graph
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, renamed_attribute, schema_file

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

WIDGET_KIND = "TestingWidget"
NAME = {"name": "name", "kind": "Text", "unique": True}
COLOR = {"name": "color", "kind": "Text", "optional": True}


PATHS_TO_THE_RENAMED_ATTRIBUTE: dict[str, str | list[Any]] = {
    "human_friendly_id": ["name__value", "color__value"],
    "display_label": "{{ color__value }}",
    "display_labels": ["color__value"],
    "order_by": ["color__value"],
    "uniqueness_constraints": [["color__value"], ["name__value"], ["name__value", "color__value"]],
}
"""Each property of the widget kind that the branch sets, with a value that names the attribute `color`."""


def _widget_schema(**properties: Any) -> SchemaRoot:
    return SchemaRoot(**schema_file(kind_definition("Widget", **properties)))


class TestReadOfTheStoredSchemaAfterTheDefaultBranchRenamedAnAttribute:
    @pytest.fixture(scope="class")
    async def rebased_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Branch:
        """A branch that sets each path, whose graph is rebased after the default branch renamed `color` to `shade`."""
        default_branch = default_branch_scope_class
        await load_schema_on_branch(db=db, branch=default_branch, schema=_widget_schema(attributes=[NAME, COLOR]))
        branch = await create_branch(db=db, branch_name="own-paths")
        await load_schema_on_branch(db=db, branch=branch, schema=_widget_schema(**PATHS_TO_THE_RENAMED_ATTRIBUTE))
        shade = renamed_attribute(branch=default_branch, kind=WIDGET_KIND, attribute=COLOR, new_name="shade")
        await load_schema_on_branch(db=db, branch=default_branch, schema=_widget_schema(attributes=[shade]))
        await rebase_branch_graph(db=db, branch=branch)
        await verify_graph(db=db)
        return branch

    async def test_read_with_validation_raises(self, db: InfrahubDatabase, rebased_branch: Branch) -> None:
        read_error = "TestingWidget: Requested unique constraint not found within node. (`color__value`)"
        with pytest.raises(ValueError, match=f"^{re.escape(read_error)}$"):
            await registry.schema.load_schema_from_db(db=db, branch=rebased_branch)

    async def test_read_without_processing_returns_each_stored_path(
        self, db: InfrahubDatabase, rebased_branch: Branch
    ) -> None:
        schema = await registry.schema.load_schema_from_db(
            db=db, branch=rebased_branch, processing=StoredSchemaProcessing.NONE
        )

        widget = schema.get_node(name=WIDGET_KIND, duplicate=False)
        assert {
            name: getattr(widget, name) for name in PATHS_TO_THE_RENAMED_ATTRIBUTE
        } == PATHS_TO_THE_RENAMED_ATTRIBUTE
        assert sorted(widget.attribute_names) == ["name", "shade"]
        assert schema.profile_names == []
