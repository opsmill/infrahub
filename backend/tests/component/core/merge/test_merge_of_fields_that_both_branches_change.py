"""The merge of a branch that changed an attribute, a relationship or a kind that the default branch also changed."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT
from infrahub.core.schema_change.enums import (
    SchemaChangeLeftOutReason,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import build_schema_change_history_reader
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.schema_load import (
    attribute_id,
    kind_definition,
    renamed_attribute,
    schema_file,
    store_default_branch_schema,
    without_menu_value,
)
from tests.node_creation import create_and_save

from .helpers import latest_merge_application, merge_with_the_components_of_a_merge

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

USER_ID = "merge-user"
PERSON = "TestingPerson"
CAR = "TestingCar"
MANUFACTURER = "TestingManufacturer"
SUPPLIER = "TestingSupplier"
EMPLOYEE = "TestingEmployee"
VENDOR = "TestingVendor"
INTERIOR = "TestingInterior"
ASSET = "TestingAsset"
RACK = "TestingRack"
REMOVAL_BRANCH = "removal-on-both"

NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
DESCRIPTION: dict[str, Any] = {"name": "description", "kind": "Text", "optional": True}
COUNTRY: dict[str, Any] = {"name": "country", "kind": "Text", "optional": True, "default_value": "unknown"}
ASSET_TAG_AS_NUMBER: dict[str, Any] = {"name": "asset_tag", "kind": "Number", "optional": True}
ASSET_TAG_AS_TEXT: dict[str, Any] = {"name": "asset_tag", "kind": "Text", "optional": True}
CONTACTS: dict[str, Any] = {
    "name": "contacts",
    "kind": "Generic",
    "peer": PERSON,
    "cardinality": "many",
    "optional": True,
}
CARS: dict[str, Any] = {"name": "cars", "kind": "Generic", "peer": CAR, "cardinality": "many", "optional": True}
LINKS: dict[str, Any] = {"name": "links", "kind": "Generic", "peer": PERSON, "cardinality": "many", "optional": True}


def _relationship_id(branch: Branch, kind: str, name: str) -> str:
    return (
        registry.schema.get_schema_branch(name=branch.name)
        .get(name=kind, duplicate=False)
        .get_relationship(name)
        .get_id()
    )


@dataclass(frozen=True)
class FieldsDataset:
    """The nodes that the default branch holds before the first branch is created."""

    person_id: str
    car_id: str
    vendor_id: str
    interior_id: str


@dataclass(frozen=True)
class MergedBranches:
    """The default branch after the merge of each branch, and the IDs that the scenarios read back."""

    default_branch: Branch
    dataset: FieldsDataset
    field_ids: dict[str, str]
    """The ID that the default branch gave each field before the merge, by `<kind>.<name>`."""

    kind_ids: dict[str, str | None]
    """The ID that the default branch gave each kind that both branches added, before the merge."""


@dataclass(frozen=True)
class StepOperations:
    applied: list[tuple[SchemaOperationType, str | None]]
    """The type and the element name of each operation that the step applied."""

    left_out: list[tuple[SchemaOperationType, str | None, SchemaChangeLeftOutReason]]
    """The type, the element name and the reason of each operation that the step left out."""


async def _applied_branch_steps(db: InfrahubDatabase, branch_name: str) -> list[StepOperations]:
    """Return the operations of each step of the latest merge of a branch that applied a schema change of the branch.

    An applied step of the branch reads the copy that the default branch got, which holds only the operations that it applied.
    """
    application = await latest_merge_application(db=db, branch_name=branch_name)
    steps = [
        step
        for step in application.steps
        if step.direction == SchemaChangeStepDirection.BRANCH_ON_DEFAULT
        and step.status == SchemaChangeStepStatus.APPLIED
    ]
    reader = build_schema_change_history_reader(db=db)
    schema_changes = await reader.list_step_schema_changes(step_ids=[step.uuid for step in steps])
    pages = await reader.list_operations(
        schema_change_ids=[schema_change.uuid for schema_change in schema_changes.values()],
        limit=SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT,
        offset=0,
    )
    return [
        StepOperations(
            applied=[
                (stored.operation.operation_type, stored.operation.element_name)
                for stored in pages[schema_changes[step.uuid].uuid].operations
            ],
            left_out=[
                (left_out.operation.operation_type, left_out.operation.element_name, left_out.reason)
                for left_out in step.left_out_operations
            ],
        )
        for step in steps
    ]


async def _attribute_values(
    db: InfrahubDatabase, branch: Branch, kind: str, names: tuple[str, ...]
) -> dict[str, tuple[Any, ...]]:
    """Return the values of these attributes of every node of a kind, by the name of the node."""
    nodes = await NodeManager.query(db=db, schema=kind, branch=branch)
    return {
        str(node.get_attribute("name").value): tuple(node.get_attribute(name).value for name in names) for node in nodes
    }


async def _peer_ids(db: InfrahubDatabase, branch: Branch, node_id: str, relationship_name: str) -> list[str]:
    node = await NodeManager.get_one(db=db, branch=branch, id=node_id, raise_on_error=True)
    return sorted(await node.get_relationship(relationship_name).get_peers(db=db))


async def _merge(db: InfrahubDatabase, branch: Branch, default_branch: Branch, dependency_provider: Provider) -> None:
    await merge_with_the_components_of_a_merge(
        compare_before_merge=True,
        db=db,
        branch=branch,
        default_branch=default_branch,
        dependency_provider=dependency_provider,
        user_id=USER_ID,
    )


async def _merge_a_removal_that_both_branches_made(
    db: InfrahubDatabase, default_branch: Branch, dependency_provider: Provider
) -> None:
    """The branch removes `description` and adds `country` in one load, then the default branch removes `description` and creates a manufacturer."""
    branch = await create_branch(branch_name=REMOVAL_BRANCH, db=db)
    without_description = {**DESCRIPTION, "state": "absent"}
    await load_schema_file(
        db=db,
        branch=branch,
        schema_file=schema_file(kind_definition("Manufacturer", attributes=[NAME, without_description, COUNTRY])),
    )
    await load_schema_file(
        db=db,
        branch=default_branch,
        schema_file=schema_file(kind_definition("Manufacturer", attributes=[NAME, without_description])),
    )
    await create_and_save(db=db, branch=default_branch, schema=MANUFACTURER, name="peugeot")
    await _merge(db=db, branch=branch, default_branch=default_branch, dependency_provider=dependency_provider)


async def _merge_an_attribute_that_both_branches_add_and_the_branch_removes(
    db: InfrahubDatabase, default_branch: Branch, dependency_provider: Provider
) -> str:
    """Return the ID that the default branch gives `asset_tag`, which each branch adds with another kind."""
    branch = await create_branch(branch_name="same-attribute-removed", db=db)
    await load_schema_file(
        db=db,
        branch=branch,
        schema_file=schema_file(kind_definition("Supplier", attributes=[NAME, ASSET_TAG_AS_NUMBER])),
    )
    await load_schema_file(
        db=db,
        branch=default_branch,
        schema_file=schema_file(kind_definition("Supplier", attributes=[NAME, ASSET_TAG_AS_TEXT])),
    )
    asset_tag_id = attribute_id(branch=default_branch, kind=SUPPLIER, name="asset_tag")
    await create_and_save(db=db, branch=default_branch, schema=SUPPLIER, name="globex", asset_tag="S-1")
    await load_schema_file(
        db=db,
        branch=branch,
        schema_file=schema_file(
            kind_definition("Supplier", attributes=[NAME, {**ASSET_TAG_AS_NUMBER, "state": "absent"}])
        ),
    )
    await _merge(db=db, branch=branch, default_branch=default_branch, dependency_provider=dependency_provider)
    return asset_tag_id


async def _merge_an_attribute_that_both_branches_add_and_the_branch_renames(
    db: InfrahubDatabase, default_branch: Branch, dependency_provider: Provider
) -> None:
    branch = await create_branch(branch_name="same-attribute-renamed", db=db)
    await load_schema_file(
        db=db,
        branch=branch,
        schema_file=schema_file(kind_definition("Employee", attributes=[NAME, ASSET_TAG_AS_NUMBER])),
    )
    await create_and_save(db=db, branch=branch, schema=EMPLOYEE, name="jim", asset_tag=12)
    await load_schema_file(
        db=db,
        branch=default_branch,
        schema_file=schema_file(kind_definition("Employee", attributes=[NAME, ASSET_TAG_AS_TEXT])),
    )
    await create_and_save(db=db, branch=default_branch, schema=EMPLOYEE, name="joe", asset_tag="P-9")
    renamed = renamed_attribute(branch, EMPLOYEE, ASSET_TAG_AS_NUMBER, "tag")
    await load_schema_file(
        db=db, branch=branch, schema_file=schema_file(kind_definition("Employee", attributes=[NAME, renamed]))
    )
    await _merge(db=db, branch=branch, default_branch=default_branch, dependency_provider=dependency_provider)


async def _merge_a_relationship_that_both_branches_add_and_the_branch_removes(
    db: InfrahubDatabase, default_branch: Branch, dependency_provider: Provider, dataset: FieldsDataset
) -> str:
    """Return the ID that the default branch gives `contacts`; the branch adds a peer through it before it removes it."""
    branch = await create_branch(branch_name="same-relationship", db=db)
    await load_schema_file(
        db=db,
        branch=branch,
        schema_file=schema_file(kind_definition("Vendor", attributes=[NAME], relationships=[CONTACTS])),
    )
    vendor = await NodeManager.get_one(db=db, branch=branch, id=dataset.vendor_id, raise_on_error=True)
    await vendor.get_relationship("contacts").update(db=db, data=[dataset.person_id])
    await vendor.save(db=db)
    await load_schema_file(
        db=db,
        branch=default_branch,
        schema_file=schema_file(kind_definition("Vendor", attributes=[NAME], relationships=[CONTACTS])),
    )
    contacts_id = _relationship_id(branch=default_branch, kind=VENDOR, name="contacts")
    await load_schema_file(
        db=db,
        branch=branch,
        schema_file=schema_file(
            kind_definition("Vendor", attributes=[NAME], relationships=[{**CONTACTS, "state": "absent"}])
        ),
    )
    await _merge(db=db, branch=branch, default_branch=default_branch, dependency_provider=dependency_provider)
    return contacts_id


async def _merge_a_relationship_added_under_the_name_of_a_rename_of_the_default_branch(
    db: InfrahubDatabase, default_branch: Branch, dependency_provider: Provider, dataset: FieldsDataset
) -> None:
    """The branch adds `links` to the person, the default branch renames `cars` to `links`, then the branch renames `links` to `owners`."""
    branch = await create_branch(branch_name="relationship-under-a-renamed-name", db=db)
    await load_schema_file(
        db=db,
        branch=branch,
        schema_file=schema_file(kind_definition("Interior", attributes=[NAME], relationships=[CARS, LINKS])),
    )
    interior = await NodeManager.get_one(db=db, branch=branch, id=dataset.interior_id, raise_on_error=True)
    await interior.get_relationship("links").update(db=db, data=[dataset.person_id])
    await interior.save(db=db)
    cars_renamed = {**CARS, "id": _relationship_id(branch=default_branch, kind=INTERIOR, name="cars"), "name": "links"}
    await load_schema_file(
        db=db,
        branch=default_branch,
        schema_file=schema_file(kind_definition("Interior", attributes=[NAME], relationships=[cars_renamed])),
    )
    links_renamed = {**LINKS, "id": _relationship_id(branch=branch, kind=INTERIOR, name="links"), "name": "owners"}
    await load_schema_file(
        db=db,
        branch=branch,
        schema_file=schema_file(kind_definition("Interior", attributes=[NAME], relationships=[CARS, links_renamed])),
    )
    await _merge(db=db, branch=branch, default_branch=default_branch, dependency_provider=dependency_provider)


async def _merge_a_generic_and_a_kind_that_inherits_from_it_that_both_branches_add(
    db: InfrahubDatabase, default_branch: Branch, dependency_provider: Provider
) -> dict[str, str | None]:
    """Return the IDs that the default branch gives both kinds; each branch loads the same file and creates a rack."""
    branch = await create_branch(branch_name="same-kinds", db=db)
    kinds = schema_file(
        without_menu_value(kind_definition("Rack", attributes=[DESCRIPTION], inherit_from=[ASSET])),
        generics=[without_menu_value(kind_definition("Asset", attributes=[NAME]))],
    )
    for changed_branch, rack_name in ((default_branch, "atl1"), (branch, "ord1")):
        await load_schema_file(db=db, branch=changed_branch, schema_file=kinds)
        await create_and_save(db=db, branch=changed_branch, schema=RACK, name=rack_name)
    schema = registry.schema.get_schema_branch(name=default_branch.name)
    kind_ids = {kind: schema.get(name=kind, duplicate=False).id for kind in (ASSET, RACK)}
    await _merge(db=db, branch=branch, default_branch=default_branch, dependency_provider=dependency_provider)
    return kind_ids


@dataclass(frozen=True)
class FieldCase:
    name: str
    schema_kind: str
    """The kind of the vertex that stores the field in the schema."""

    kind: str
    field_name: str


FIELD_CASES: list[FieldCase] = [
    FieldCase(name="attribute", schema_kind="SchemaAttribute", kind=SUPPLIER, field_name="asset_tag"),
    FieldCase(name="relationship", schema_kind="SchemaRelationship", kind=VENDOR, field_name="contacts"),
]


class TestMergeOfFieldsThatBothBranchesChange:
    """Each scenario creates a branch of its own after the merge of the scenario before it, and changes only its own kinds.

    The person, the car, the vendor and the interior exist on the default branch before the first branch, and the
    interior holds the car through `cars`.
    """

    @pytest.fixture(scope="class")
    async def merged_branches(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        dependency_provider_scope_class: Provider,
    ) -> MergedBranches:
        default_branch = default_branch_scope_class
        await store_default_branch_schema(db=db, default_branch=default_branch)
        await load_schema_file(
            db=db,
            branch=default_branch,
            schema_file=schema_file(
                kind_definition("Person", attributes=[NAME]),
                kind_definition("Car", attributes=[NAME]),
                kind_definition("Manufacturer", attributes=[NAME, DESCRIPTION]),
                kind_definition("Supplier", attributes=[NAME]),
                kind_definition("Employee", attributes=[NAME]),
                kind_definition("Vendor", attributes=[NAME]),
                kind_definition("Interior", attributes=[NAME], relationships=[CARS]),
            ),
        )
        person = await create_and_save(db=db, branch=default_branch, schema=PERSON, name="john")
        car = await create_and_save(db=db, branch=default_branch, schema=CAR, name="megane")
        await create_and_save(db=db, branch=default_branch, schema=MANUFACTURER, name="renault", description="French")
        await create_and_save(db=db, branch=default_branch, schema=SUPPLIER, name="acme")
        await create_and_save(db=db, branch=default_branch, schema=EMPLOYEE, name="ann")
        vendor = await create_and_save(db=db, branch=default_branch, schema=VENDOR, name="initech")
        interior = await create_and_save(db=db, branch=default_branch, schema=INTERIOR, name="wool", cars=[car.id])
        dataset = FieldsDataset(person_id=person.id, car_id=car.id, vendor_id=vendor.id, interior_id=interior.id)

        await _merge_a_removal_that_both_branches_made(
            db=db, default_branch=default_branch, dependency_provider=dependency_provider_scope_class
        )
        asset_tag_id = await _merge_an_attribute_that_both_branches_add_and_the_branch_removes(
            db=db, default_branch=default_branch, dependency_provider=dependency_provider_scope_class
        )
        await _merge_an_attribute_that_both_branches_add_and_the_branch_renames(
            db=db, default_branch=default_branch, dependency_provider=dependency_provider_scope_class
        )
        contacts_id = await _merge_a_relationship_that_both_branches_add_and_the_branch_removes(
            db=db, default_branch=default_branch, dependency_provider=dependency_provider_scope_class, dataset=dataset
        )
        await _merge_a_relationship_added_under_the_name_of_a_rename_of_the_default_branch(
            db=db, default_branch=default_branch, dependency_provider=dependency_provider_scope_class, dataset=dataset
        )
        kind_ids = await _merge_a_generic_and_a_kind_that_inherits_from_it_that_both_branches_add(
            db=db, default_branch=default_branch, dependency_provider=dependency_provider_scope_class
        )
        return MergedBranches(
            default_branch=default_branch,
            dataset=dataset,
            field_ids={f"{SUPPLIER}.asset_tag": asset_tag_id, f"{VENDOR}.contacts": contacts_id},
            kind_ids=kind_ids,
        )

    async def test_step_applies_the_addition_and_leaves_out_the_removal_that_the_default_branch_already_made(
        self, db: InfrahubDatabase, merged_branches: MergedBranches
    ) -> None:
        assert await _applied_branch_steps(db=db, branch_name=REMOVAL_BRANCH) == [
            StepOperations(
                applied=[(SchemaOperationType.ELEMENT_ADD, "country")],
                left_out=[
                    (
                        SchemaOperationType.ELEMENT_REMOVE,
                        "description",
                        SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_DEFAULT_BRANCH,
                    )
                ],
            )
        ]

    async def test_added_attribute_reaches_the_node_that_the_default_branch_created_after_the_branch(
        self, db: InfrahubDatabase, merged_branches: MergedBranches
    ) -> None:
        assert await _attribute_values(
            db=db, branch=merged_branches.default_branch, kind=MANUFACTURER, names=("country",)
        ) == {"renault": ("unknown",), "peugeot": ("unknown",)}

    @pytest.mark.parametrize("case", FIELD_CASES, ids=lambda case: case.name)
    async def test_field_that_both_branches_add_and_the_branch_removes_is_stored_once_with_the_id_of_the_default_branch(
        self, db: InfrahubDatabase, merged_branches: MergedBranches, case: FieldCase
    ) -> None:
        default_branch = merged_branches.default_branch
        kind = registry.schema.get_schema_branch(name=default_branch.name).get(name=case.kind, duplicate=False)

        vertices = await NodeManager.query(
            db=db,
            schema=case.schema_kind,
            branch=default_branch,
            filters={
                "name__value": case.field_name,
                "node__name__value": kind.name,
                "node__namespace__value": kind.namespace,
            },
        )

        assert [vertex.id for vertex in vertices] == [merged_branches.field_ids[f"{case.kind}.{case.field_name}"]]

    async def test_attribute_that_both_branches_add_and_the_branch_removes_keeps_the_values_of_the_default_branch(
        self, db: InfrahubDatabase, merged_branches: MergedBranches
    ) -> None:
        assert await _attribute_values(
            db=db, branch=merged_branches.default_branch, kind=SUPPLIER, names=("asset_tag",)
        ) == {"acme": (None,), "globex": ("S-1",)}

    async def test_relationship_that_both_branches_add_and_the_branch_removes_drops_the_peer_that_the_branch_added(
        self, db: InfrahubDatabase, merged_branches: MergedBranches
    ) -> None:
        assert (
            await _peer_ids(
                db=db,
                branch=merged_branches.default_branch,
                node_id=merged_branches.dataset.vendor_id,
                relationship_name="contacts",
            )
            == []
        )

    async def test_attribute_that_both_branches_add_and_the_branch_renames_is_kept_beside_the_one_of_the_default_branch_with_its_values(
        self, db: InfrahubDatabase, merged_branches: MergedBranches
    ) -> None:
        default_branch = merged_branches.default_branch
        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)

        for schema in (stored_schema, registry.schema.get_schema_branch(name=default_branch.name)):
            assert sorted(schema.get(name=EMPLOYEE, duplicate=False).attribute_names) == ["asset_tag", "name", "tag"]
        assert await _attribute_values(db=db, branch=default_branch, kind=EMPLOYEE, names=("asset_tag", "tag")) == {
            "ann": (None, None),
            "jim": (None, 12),
            "joe": ("P-9", None),
        }

    async def test_relationships_renamed_to_links_and_to_owners_keep_their_identifiers_and_peers(
        self, db: InfrahubDatabase, merged_branches: MergedBranches
    ) -> None:
        default_branch = merged_branches.default_branch
        dataset = merged_branches.dataset
        interior = (await registry.schema.load_schema_from_db(db=db, branch=default_branch)).get(
            name=INTERIOR, duplicate=False
        )

        assert {name: interior.get_relationship(name).identifier for name in ("links", "owners")} == {
            "links": "testingcar__testinginterior",
            "owners": "testinginterior__testingperson",
        }
        assert {
            name: await _peer_ids(db=db, branch=default_branch, node_id=dataset.interior_id, relationship_name=name)
            for name in ("links", "owners")
        } == {"links": [dataset.car_id], "owners": [dataset.person_id]}

    async def test_kinds_that_both_branches_add_alike_are_stored_once_with_the_nodes_of_both_branches(
        self, db: InfrahubDatabase, merged_branches: MergedBranches
    ) -> None:
        default_branch = merged_branches.default_branch

        stored_ids = {
            kind: [
                vertex.id
                for vertex in await NodeManager.query(
                    db=db,
                    schema=schema_kind,
                    branch=default_branch,
                    filters={"namespace__value": "Testing", "name__value": kind.removeprefix("Testing")},
                )
            ]
            for kind, schema_kind in ((ASSET, "SchemaGeneric"), (RACK, "SchemaNode"))
        }

        assert stored_ids == {kind: [kind_id] for kind, kind_id in merged_branches.kind_ids.items()}
        assert await _attribute_values(db=db, branch=default_branch, kind=RACK, names=("description",)) == {
            "atl1": (None,),
            "ord1": (None,),
        }
