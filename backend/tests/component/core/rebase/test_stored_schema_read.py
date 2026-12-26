"""The read of the stored schema of a branch whose own path names an attribute that the default branch renamed."""

from __future__ import annotations

import re
from dataclasses import dataclass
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


@dataclass(frozen=True)
class PathToTheRenamedAttribute:
    name: str
    """The property of the widget kind that the branch sets, which names the attribute `color`."""

    value: str | list[Any]
    read_error: str
    """The message of the `ValueError` that the validated read raises after the graph of the branch is rebased."""


PATHS_TO_THE_RENAMED_ATTRIBUTE = [
    PathToTheRenamedAttribute(
        name="human_friendly_id",
        value=["name__value", "color__value"],
        read_error="TestingWidget.uniqueness_constraints: color__value is invalid on schema TestingWidget",
    ),
    PathToTheRenamedAttribute(
        name="display_label",
        value="{{ color__value }}",
        read_error="TestingWidget.display_label: color__value is invalid on schema TestingWidget",
    ),
    PathToTheRenamedAttribute(
        name="display_labels",
        value=["color__value"],
        read_error="TestingWidget.display_labels: color__value is invalid on schema TestingWidget",
    ),
    PathToTheRenamedAttribute(
        name="order_by",
        value=["color__value"],
        read_error="TestingWidget.order_by: attribute 'color' not defined on this schema (entry: 'color__value').",
    ),
    PathToTheRenamedAttribute(
        name="uniqueness_constraints",
        value=[["color__value"], ["name__value"]],
        read_error="TestingWidget: Requested unique constraint not found within node. (`color__value`)",
    ),
]


def _widget_schema(**properties: Any) -> SchemaRoot:
    return SchemaRoot(**schema_file(kind_definition("Widget", **properties)))


class TestReadOfTheStoredSchemaAfterTheDefaultBranchRenamedAnAttribute:
    @pytest.fixture(scope="class")
    async def rebased_branches(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> dict[str, Branch]:
        """Return one branch for each path, whose graph is rebased after the default branch renamed `color` to `shade`."""
        default_branch = default_branch_scope_class
        await load_schema_on_branch(db=db, branch=default_branch, schema=_widget_schema(attributes=[NAME, COLOR]))
        branches: dict[str, Branch] = {}
        for path in PATHS_TO_THE_RENAMED_ATTRIBUTE:
            branches[path.name] = await create_branch(db=db, branch_name=path.name.replace("_", "-"))
            await load_schema_on_branch(
                db=db, branch=branches[path.name], schema=_widget_schema(**{path.name: path.value})
            )
        shade = renamed_attribute(branch=default_branch, kind=WIDGET_KIND, attribute=COLOR, new_name="shade")
        await load_schema_on_branch(db=db, branch=default_branch, schema=_widget_schema(attributes=[shade]))
        for branch in branches.values():
            await rebase_branch_graph(db=db, branch=branch)
        await verify_graph(db=db)
        return branches

    @pytest.mark.parametrize("path", [pytest.param(path, id=path.name) for path in PATHS_TO_THE_RENAMED_ATTRIBUTE])
    async def test_read_with_validation_raises(
        self, db: InfrahubDatabase, rebased_branches: dict[str, Branch], path: PathToTheRenamedAttribute
    ) -> None:
        with pytest.raises(ValueError, match=f"^{re.escape(path.read_error)}$"):
            await registry.schema.load_schema_from_db(db=db, branch=rebased_branches[path.name])

    @pytest.mark.parametrize("path", [pytest.param(path, id=path.name) for path in PATHS_TO_THE_RENAMED_ATTRIBUTE])
    async def test_read_without_processing_returns_the_stored_path(
        self, db: InfrahubDatabase, rebased_branches: dict[str, Branch], path: PathToTheRenamedAttribute
    ) -> None:
        schema = await registry.schema.load_schema_from_db(
            db=db, branch=rebased_branches[path.name], processing=StoredSchemaProcessing.NONE
        )

        widget = schema.get_node(name=WIDGET_KIND, duplicate=False)
        assert getattr(widget, path.name) == path.value
        assert sorted(widget.attribute_names) == ["name", "shade"]
        assert schema.profile_names == []
