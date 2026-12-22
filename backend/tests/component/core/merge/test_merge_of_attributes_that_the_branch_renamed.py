"""The merge of a branch that renamed an attribute, with a schema change that the default branch made after the branch."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.db_validation import active_value_labels
from tests.helpers.schema_load import (
    kind_definition,
    renamed_attribute,
    schema_file,
    store_default_branch_schema,
)
from tests.node_creation import create_and_save

from .helpers import merge_with_the_components_of_a_merge

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

USER_ID = "merge-user"
DEVICE = "TestingDevice"
SLOT = "TestingSlot"
DATA_SLOT = "TestingDataSlot"

NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
MODEL: dict[str, Any] = {"name": "model", "kind": "Text", "optional": True}
SERIAL: dict[str, Any] = {"name": "serial", "kind": "Text", "unique": True}


@dataclass(frozen=True)
class MergedRename:
    default_branch: Branch
    node_ids: dict[str, str]
    """The ID of each node that the scenario reads back, by its name."""


async def _store_the_device_and_the_slot_kinds(db: InfrahubDatabase, default_branch: Branch) -> str:
    """Load the device kind and the slot generic on the default branch, and return the ID of the device `d1`."""
    await store_default_branch_schema(db=db, default_branch=default_branch)
    await load_schema_file(
        db=db,
        branch=default_branch,
        schema_file=schema_file(
            kind_definition("Device", attributes=[NAME, MODEL]),
            generics=[kind_definition("Slot", attributes=[NAME, SERIAL])],
        ),
    )
    device = await create_and_save(db=db, branch=default_branch, schema=DEVICE, name="d1", model="9300")
    return device.id


@pytest.mark.usefixtures("pinned_merge_failure_grace_period")
class TestMergeOfAKindChangeOfTheDefaultBranchToAnAttributeThatTheBranchRenamed:
    """The branch renames `model` to `hardware_model` and creates `b2`, then the default branch changes the kind of `model` to `TextArea`."""

    @pytest.fixture(scope="class")
    async def merged_rename(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        dependency_provider_scope_class: Provider,
    ) -> MergedRename:
        default_branch = default_branch_scope_class
        device_id = await _store_the_device_and_the_slot_kinds(db=db, default_branch=default_branch)

        branch = await create_branch(branch_name="model-renamed", db=db)
        await load_schema_file(
            db=db,
            branch=branch,
            schema_file=schema_file(
                kind_definition("Device", attributes=[NAME, renamed_attribute(branch, DEVICE, MODEL, "hardware_model")])
            ),
        )
        created_on_branch = await create_and_save(db=db, branch=branch, schema=DEVICE, name="b2", hardware_model="100")
        await load_schema_file(
            db=db,
            branch=default_branch,
            schema_file=schema_file(kind_definition("Device", attributes=[NAME, {**MODEL, "kind": "TextArea"}])),
        )

        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider_scope_class,
            user_id=USER_ID,
        )
        return MergedRename(default_branch=default_branch, node_ids={"d1": device_id, "b2": created_on_branch.id})

    async def test_default_branch_schema_gives_the_kind_of_the_default_branch_to_the_attribute_under_its_new_name(
        self, db: InfrahubDatabase, merged_rename: MergedRename
    ) -> None:
        default_branch = merged_rename.default_branch
        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)

        for schema in (stored_schema, registry.schema.get_schema_branch(name=default_branch.name)):
            device = schema.get(name=DEVICE, duplicate=False)
            assert {attribute.name: attribute.kind for attribute in device.attributes} == {
                "name": "Text",
                "hardware_model": "TextArea",
            }

    async def test_values_under_the_new_name_are_stored_as_the_kind_of_the_default_branch_stores_them(
        self, db: InfrahubDatabase, merged_rename: MergedRename
    ) -> None:
        default_branch = merged_rename.default_branch
        node_ids = merged_rename.node_ids
        devices = await NodeManager.get_many(db=db, branch=default_branch, ids=list(node_ids.values()))

        assert {name: devices[node_id].get_attribute("hardware_model").value for name, node_id in node_ids.items()} == {
            "d1": "9300",
            "b2": "100",
        }
        # A `TextArea` value is not indexed, unlike a `Text` value.
        assert {
            name: await active_value_labels(
                db=db, node_id=node_id, attribute_name="hardware_model", branch_name=default_branch.name
            )
            for name, node_id in node_ids.items()
        } == {"d1": [["AttributeValue"]], "b2": [["AttributeValue"]]}


@pytest.mark.usefixtures("pinned_merge_failure_grace_period")
class TestMergeOfARenameOnAGenericToAKindThatOnlyTheDefaultBranchAdded:
    """The branch renames `serial` of the slot generic to `serial_number`.

    The default branch then adds the data slot kind, which inherits the generic, and creates `data-1`.
    """

    @pytest.fixture(scope="class")
    async def merged_rename(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        dependency_provider_scope_class: Provider,
    ) -> MergedRename:
        default_branch = default_branch_scope_class
        await _store_the_device_and_the_slot_kinds(db=db, default_branch=default_branch)

        branch = await create_branch(branch_name="slot-serial-renamed", db=db)
        await load_schema_file(
            db=db,
            branch=branch,
            schema_file=schema_file(
                generics=[
                    kind_definition("Slot", attributes=[NAME, renamed_attribute(branch, SLOT, SERIAL, "serial_number")])
                ]
            ),
        )
        await load_schema_file(
            db=db,
            branch=default_branch,
            schema_file=schema_file(kind_definition("DataSlot", inherit_from=[SLOT])),
        )
        data_slot = await create_and_save(db=db, branch=default_branch, schema=DATA_SLOT, name="data-1", serial="S3")

        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider_scope_class,
            user_id=USER_ID,
        )
        return MergedRename(default_branch=default_branch, node_ids={"data-1": data_slot.id})

    async def test_kind_that_only_the_default_branch_added_holds_the_attribute_under_its_new_name(
        self, db: InfrahubDatabase, merged_rename: MergedRename
    ) -> None:
        default_branch = merged_rename.default_branch
        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)

        for schema in (stored_schema, registry.schema.get_schema_branch(name=default_branch.name)):
            data_slot = schema.get(name=DATA_SLOT, duplicate=False)
            assert {attribute.name: attribute.unique for attribute in data_slot.attributes} == {
                "name": True,
                "serial_number": True,
            }

    async def test_node_of_the_kind_that_only_the_default_branch_added_keeps_its_value_under_the_new_name(
        self, db: InfrahubDatabase, merged_rename: MergedRename
    ) -> None:
        data_slot = await NodeManager.get_one(
            db=db,
            branch=merged_rename.default_branch,
            id=merged_rename.node_ids["data-1"],
            raise_on_error=True,
        )

        assert data_slot.get_attribute("serial_number").value == "S3"


@pytest.mark.usefixtures("pinned_merge_failure_grace_period")
async def test_human_friendly_id_that_names_an_attribute_added_on_both_branches_takes_its_name_on_the_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    """The branch identifies devices by the attribute that both branches added, then renames it to `tag`."""
    await store_default_branch_schema(db=db, default_branch=default_branch)
    device = kind_definition("Device", attributes=[NAME])
    await load_schema_file(db=db, branch=default_branch, schema_file=schema_file(device))
    branch = await create_branch(branch_name="asset-tag-renamed", db=db)
    asset_tag = {"name": "asset_tag", "kind": "Text", "optional": True}
    device_with_an_asset_tag = kind_definition("Device", attributes=[NAME, asset_tag])
    await load_schema_file(db=db, branch=default_branch, schema_file=schema_file(device_with_an_asset_tag))
    await load_schema_file(db=db, branch=branch, schema_file=schema_file(device_with_an_asset_tag))
    await load_schema_file(
        db=db,
        branch=branch,
        schema_file=schema_file({**device_with_an_asset_tag, "human_friendly_id": ["asset_tag__value"]}),
    )
    await load_schema_file(
        db=db,
        branch=branch,
        schema_file=schema_file(
            kind_definition(
                "Device",
                attributes=[NAME, renamed_attribute(branch=branch, kind=DEVICE, attribute=asset_tag, new_name="tag")],
            )
        ),
    )

    await merge_with_the_components_of_a_merge(
        compare_before_merge=True,
        db=db,
        branch=branch,
        default_branch=default_branch,
        dependency_provider=dependency_provider,
        user_id=USER_ID,
    )

    merged_device = registry.schema.get_schema_branch(name=default_branch.name).get(name=DEVICE, duplicate=False)
    assert (sorted(merged_device.attribute_names), merged_device.human_friendly_id) == (
        ["asset_tag", "name", "tag"],
        ["tag__value"],
    )
