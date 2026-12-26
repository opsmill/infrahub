"""A branch and a default branch that each loaded two schema files and wrote nodes after the branch was created."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.schema import SchemaRoot
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, renamed_attribute, schema_file
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

WIDGET_KIND = "TestingWidget"
NAME: dict[str, Any] = {"name": "name", "kind": "Text"}
OWNER: dict[str, Any] = {"name": "owner", "kind": "Text", "optional": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
NOTE: dict[str, Any] = {"name": "note", "kind": "Text", "optional": True}
SIZE: dict[str, Any] = {"name": "size", "kind": "Number", "optional": True, "default_value": 3}
WEIGHT: dict[str, Any] = {"name": "weight", "kind": "Number", "optional": True, "default_value": 7}

UNCHANGED = "unchanged"
CHANGED_ON_THE_BRANCH = "changed-on-the-branch"
CHANGED_ON_THE_DEFAULT_BRANCH = "changed-on-the-default-branch"
CREATED_ON_THE_BRANCH = "created-on-the-branch"
CREATED_ON_THE_DEFAULT_BRANCH_BEFORE_ITS_LOADS = "created-on-the-default-branch-before-its-loads"
CREATED_ON_THE_DEFAULT_BRANCH_AFTER_ITS_LOADS = "created-on-the-default-branch-after-its-loads"


@dataclass(frozen=True)
class ChangesOnBothSides:
    branch: Branch
    widget_ids: dict[str, str]
    """The ID of each widget, by its name."""


async def change_both_sides(db: InfrahubDatabase, default_branch: Branch, branch_name: str) -> ChangesOnBothSides:
    """Create a branch and change the schema and the widgets on both sides.

    The default branch, which holds the core schema in the database, adds `size`, then renames `color` to `paint`. The
    branch adds `weight`, then removes `note`. The branch changes the `owner` of one widget twice, so it holds an edge that it
    closed.
    """

    async def load(branch: Branch, *attributes: dict[str, Any]) -> None:
        schema = SchemaRoot(**schema_file(kind_definition("Widget", attributes=attributes)))
        await load_schema_on_branch(db=db, branch=branch, schema=schema)

    widget_ids: dict[str, str] = {}

    async def create(branch: Branch, name: str, **values: str) -> None:
        widget = await create_and_save(db=db, branch=branch, schema=WIDGET_KIND, name=name, owner="first", **values)
        widget_ids[name] = widget.id

    async def set_owner(branch: Branch, name: str, owner: str) -> None:
        widget = await NodeManager.get_one(db=db, branch=branch, id=widget_ids[name], raise_on_error=True)
        widget.get_attribute("owner").value = owner
        await widget.save(db=db)

    await load(default_branch, NAME, OWNER, COLOR, NOTE)
    for name in (UNCHANGED, CHANGED_ON_THE_BRANCH, CHANGED_ON_THE_DEFAULT_BRANCH):
        await create(default_branch, name, color="red")
    branch = await create_branch(db=db, branch_name=branch_name)

    await create(default_branch, CREATED_ON_THE_DEFAULT_BRANCH_BEFORE_ITS_LOADS, color="red")
    await set_owner(default_branch, CHANGED_ON_THE_DEFAULT_BRANCH, "default")
    await load(default_branch, SIZE)
    await load(default_branch, renamed_attribute(default_branch, WIDGET_KIND, COLOR, "paint"))
    await create(default_branch, CREATED_ON_THE_DEFAULT_BRANCH_AFTER_ITS_LOADS, paint="red")

    await set_owner(branch, CHANGED_ON_THE_BRANCH, "second")
    await load(branch, WEIGHT)
    await create(branch, CREATED_ON_THE_BRANCH, color="red")
    await load(branch, {**NOTE, "state": "absent"})
    await set_owner(branch, CHANGED_ON_THE_BRANCH, "third")
    return ChangesOnBothSides(branch=branch, widget_ids=widget_ids)
