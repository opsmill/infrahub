from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.constants import BranchSupportType, SchemaPathType
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.schema.node_attribute_add import NodeAttributeAddMigration
from infrahub.core.migrations.shared import MigrationInput
from infrahub.core.node import Node
from infrahub.core.path import SchemaPath
from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, SchemaRoot
from infrahub.core.timestamp import Timestamp
from tests.constants import TestKind
from tests.helpers.agnostic_edges import remove_attribute_from_schema
from tests.helpers.schema import CAR_SCHEMA, load_schema

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

VEHICLE_KIND = "TestingVehicle"
TRUCK_KIND = "TestingTruck"

TRUCK_SCHEMA = SchemaRoot(
    generics=[
        GenericSchema(
            name="Vehicle",
            namespace="Testing",
            attributes=[
                AttributeSchema(name="color", kind="Text", optional=True),
                AttributeSchema(name="serial", kind="Number", optional=True, branch=BranchSupportType.AGNOSTIC),
            ],
        ),
    ],
    nodes=[
        NodeSchema(
            name="Truck",
            namespace="Testing",
            inherit_from=[VEHICLE_KIND],
            attributes=[
                AttributeSchema(name="name", kind="Text"),
                AttributeSchema(name="size", kind="Text", optional=True),
                AttributeSchema(name="trim", kind="Text", optional=True),
            ],
        ),
    ],
)


@dataclass(frozen=True)
class RemovedAttributesDataset:
    branch_before_removal: Branch
    branch_after_removal: Branch
    ids: dict[str, str]


@dataclass(frozen=True, kw_only=True)
class AnyAttributeFilterCase:
    name: str
    filters: dict[str, Any]
    expected: set[str]
    """Trucks found on the default branch and on a branch created after the removal."""
    expected_before_removal: set[str]
    """Trucks found on the branch created before the removal, which removed `trim` itself."""
    partial_match: bool = False


ANY_ATTRIBUTE_FILTER_CASES = [
    AnyAttributeFilterCase(
        name="empty_partial_match",
        filters={"any__value": ""},
        partial_match=True,
        expected={"red-truck", "blue-truck", "big-truck"},
        expected_before_removal={"red-truck", "blue-truck", "big-truck"},
    ),
    AnyAttributeFilterCase(
        name="partial_match",
        filters={"any__value": "re"},
        partial_match=True,
        expected={"red-truck"},
        expected_before_removal={"red-truck", "blue-truck"},
    ),
    AnyAttributeFilterCase(
        name="value",
        filters={"any__value": "red"},
        expected={"red-truck"},
        expected_before_removal={"red-truck", "blue-truck"},
    ),
    AnyAttributeFilterCase(
        name="values",
        filters={"any__values": ["red"]},
        expected={"red-truck"},
        expected_before_removal={"red-truck", "blue-truck"},
    ),
    AnyAttributeFilterCase(
        name="attribute_keyword",
        filters={"attribute__value": "red"},
        expected={"red-truck"},
        expected_before_removal={"red-truck", "blue-truck"},
    ),
    AnyAttributeFilterCase(
        name="branch_agnostic_attribute",
        filters={"any__value": 300},
        expected=set(),
        expected_before_removal={"red-truck", "blue-truck"},
    ),
    AnyAttributeFilterCase(
        name="attribute_removed_and_added_again",
        filters={"any__value": "big"},
        expected={"big-truck"},
        expected_before_removal={"red-truck", "blue-truck", "big-truck"},
    ),
    AnyAttributeFilterCase(
        name="attribute_removed_on_a_branch",
        filters={"any__value": "lux"},
        expected={"red-truck", "blue-truck"},
        expected_before_removal=set(),
    ),
    AnyAttributeFilterCase(
        name="flag",
        filters={"any__is_protected": True},
        expected={"red-truck"},
        expected_before_removal={"red-truck", "blue-truck"},
    ),
    AnyAttributeFilterCase(
        name="source",
        filters={"any__source__id": "alice"},
        expected={"red-truck"},
        expected_before_removal={"red-truck", "blue-truck"},
    ),
    AnyAttributeFilterCase(
        name="owner",
        filters={"any__owner__id": "alice"},
        expected={"red-truck"},
        expected_before_removal={"red-truck", "blue-truck"},
    ),
]


async def _remove_attribute(db: InfrahubDatabase, branch: Branch, kind: str, attribute_name: str) -> None:
    result = await remove_attribute_from_schema(
        db=db, branch=branch, at=Timestamp(), kind=kind, attribute_name=attribute_name
    )
    assert not result.errors
    assert result.nbr_migrations_executed


async def _add_attribute_again(db: InfrahubDatabase, branch: Branch, schema: NodeSchema, attribute_name: str) -> None:
    schema_without_attribute = schema.duplicate()
    schema_without_attribute.attributes = [attr for attr in schema.attributes if attr.name != attribute_name]
    registry.schema.set(name=schema.kind, schema=schema, branch=branch.name)

    migration = NodeAttributeAddMigration(
        previous_node_schema=schema_without_attribute,
        new_node_schema=schema,
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=schema.kind, field_name=attribute_name),
    )
    result = await migration.execute(migration_input=MigrationInput(db=db, at=Timestamp()), branch=branch)
    assert not result.errors
    assert result.nbr_migrations_executed


class TestAnyAttributeFilter:
    """A filter on any attribute finds a node when at least one attribute that the node still has matches."""

    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> RemovedAttributesDataset:
        default_branch = default_branch_scope_class
        await load_schema(db=db, schema=CAR_SCHEMA)
        await load_schema(db=db, schema=TRUCK_SCHEMA)

        ids: dict[str, str] = {}
        alice = await Node.init(db=db, schema=TestKind.PERSON)
        await alice.new(db=db, name="alice")
        await alice.save(db=db)
        ids["alice"] = alice.id

        def set_by_alice(value: str) -> dict[str, Any]:
            return {"value": value, "is_protected": True, "source": alice.id, "owner": alice.id}

        trucks: dict[str, dict[str, Any]] = {
            "red-truck": {
                "name": set_by_alice("red"),
                "color": set_by_alice("red"),
                "serial": 300,
                "size": "big",
                "trim": "lux",
            },
            "blue-truck": {
                "name": "blue",
                "color": set_by_alice("red"),
                "serial": 300,
                "size": "big",
                "trim": "lux",
            },
            "big-truck": {"name": "big", "size": "big"},
        }
        for name, values in trucks.items():
            truck = await Node.init(db=db, schema=TRUCK_KIND)
            await truck.new(db=db, **values)
            await truck.save(db=db)
            ids[name] = truck.id

        branch_before_removal = await create_branch(db=db, branch_name="before-removal")

        truck_schema = registry.schema.get_node_schema(name=TRUCK_KIND, branch=default_branch)
        await _remove_attribute(db=db, branch=default_branch, kind=TRUCK_KIND, attribute_name="size")
        await _add_attribute_again(db=db, branch=default_branch, schema=truck_schema, attribute_name="size")
        await _remove_attribute(db=db, branch=default_branch, kind=VEHICLE_KIND, attribute_name="color")
        await _remove_attribute(db=db, branch=default_branch, kind=VEHICLE_KIND, attribute_name="serial")
        await _remove_attribute(db=db, branch=branch_before_removal, kind=TRUCK_KIND, attribute_name="trim")

        return RemovedAttributesDataset(
            branch_before_removal=branch_before_removal,
            branch_after_removal=await create_branch(db=db, branch_name="after-removal"),
            ids=ids,
        )

    @pytest.mark.parametrize("case", ANY_ATTRIBUTE_FILTER_CASES, ids=lambda case: case.name)
    async def test_removed_attribute_does_not_change_the_result(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: RemovedAttributesDataset,
        case: AnyAttributeFilterCase,
    ) -> None:
        filters = {key: dataset.ids[value] if key.endswith("__id") else value for key, value in case.filters.items()}
        names_by_id = {node_id: name for name, node_id in dataset.ids.items()}
        found: dict[str, tuple[set[str], int]] = {}
        for branch in (default_branch_scope_class, dataset.branch_after_removal, dataset.branch_before_removal):
            nodes = await NodeManager.query(
                db=db, schema=TRUCK_KIND, branch=branch, filters=filters, partial_match=case.partial_match
            )
            count = await NodeManager.count(
                db=db, schema=TRUCK_KIND, branch=branch, filters=filters, partial_match=case.partial_match
            )
            found[branch.name] = ({names_by_id[node.id] for node in nodes}, count)

        assert found == {
            default_branch_scope_class.name: (case.expected, len(case.expected)),
            dataset.branch_after_removal.name: (case.expected, len(case.expected)),
            dataset.branch_before_removal.name: (case.expected_before_removal, len(case.expected_before_removal)),
        }
