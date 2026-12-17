from typing import Any
from unittest.mock import AsyncMock

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import RelationshipCardinality, RelationshipKind, SchemaPathType
from infrahub.core.path import GroupedDataPaths, SchemaPath
from infrahub.core.schema import GenericSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.validators.model import SchemaConstraintValidatorRequest
from infrahub.core.validators.relationship.peer import RelationshipPeerParentChecker


def _parent(identifier: str) -> RelationshipSchema:
    return RelationshipSchema(
        name="device",
        peer="TestingDevice",
        kind=RelationshipKind.PARENT,
        cardinality=RelationshipCardinality.ONE,
        optional=False,
        identifier=identifier,
    )


async def test_generic_without_parent_relationship_checks_each_inheriting_node(monkeypatch: pytest.MonkeyPatch) -> None:
    schema = SchemaRoot(
        generics=[
            GenericSchema(
                name="HasSubInterface",
                namespace="Testing",
                relationships=[
                    RelationshipSchema(
                        name="sub_interfaces",
                        peer="TestingSubInterface",
                        cardinality=RelationshipCardinality.MANY,
                        identifier="testing__sub_interfaces",
                        common_parent="device",
                    )
                ],
            )
        ],
        nodes=[
            NodeSchema(name="Device", namespace="Testing"),
            NodeSchema(
                name="PhysicalInterface",
                namespace="Testing",
                inherit_from=["TestingHasSubInterface"],
                relationships=[_parent("testing__physical_device")],
            ),
            NodeSchema(
                name="VirtualInterface",
                namespace="Testing",
                inherit_from=["TestingHasSubInterface"],
                relationships=[_parent("testing__virtual_device")],
            ),
            NodeSchema(name="SubInterface", namespace="Testing", relationships=[_parent("testing__sub_device")]),
        ],
    )
    schema_branch = SchemaBranch(cache={}, name="main")
    schema_branch.load_schema(schema=schema)
    schema_branch.process_inheritance()

    checked: list[tuple[str, str]] = []

    async def init(**kwargs: Any) -> AsyncMock:
        checked.append((kwargs["node_schema"].kind, kwargs["parent_relationship"].identifier))
        return AsyncMock(get_paths=AsyncMock(return_value=GroupedDataPaths()))

    query_class = AsyncMock(init=init)
    monkeypatch.setattr(RelationshipPeerParentChecker, "query_classes", [query_class])

    request = SchemaConstraintValidatorRequest(
        branch=Branch(name="main"),
        constraint_name="relationship.common_parent.update",
        node_schema=schema_branch.get_generic(name="TestingHasSubInterface", duplicate=False),
        schema_path=SchemaPath(
            path_type=SchemaPathType.RELATIONSHIP,
            schema_kind="TestingHasSubInterface",
            field_name="sub_interfaces",
            property_name="common_parent",
        ),
        schema_branch=schema_branch,
    )

    results = await RelationshipPeerParentChecker(db=AsyncMock()).check(request=request)

    assert sorted(checked) == [
        ("TestingPhysicalInterface", "testing__physical_device"),
        ("TestingVirtualInterface", "testing__virtual_device"),
    ]
    assert len(results) == 2
