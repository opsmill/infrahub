from dataclasses import dataclass

import pytest

from infrahub.core.constants import InfrahubKind, RelationshipCardinality, RelationshipKind
from infrahub.core.schema import SchemaRoot, core_models
from infrahub.core.schema.schema_branch import SchemaBranch
from tests.constants import TestKind
from tests.helpers.schema import DEVICE_SCHEMA
from tests.helpers.schema.device import DEVICE, INTERFACE, INTERFACE_HOLDER


@pytest.fixture
def device_schema_branch() -> SchemaBranch:
    schema_branch = SchemaBranch(cache={}, name="test")
    schema = SchemaRoot(generics=[INTERFACE_HOLDER, INTERFACE], nodes=[DEVICE])
    schema_branch.load_schema(schema=SchemaRoot(**core_models).merge(schema=schema))
    schema_branch.process()
    return schema_branch


async def test_template_keeps_member_of_groups(device_schema_branch: SchemaBranch) -> None:
    device_template = device_schema_branch.get_template(name=f"Template{TestKind.DEVICE}", duplicate=False)

    member_rel = device_template.get_relationship(name="member_of_groups")
    assert member_rel.kind == RelationshipKind.GROUP
    assert member_rel.identifier == "group_member"

    subscriber_rel = device_template.get_relationship(name="subscriber_of_groups")
    assert subscriber_rel.kind == RelationshipKind.GROUP
    assert subscriber_rel.identifier == "group_subscriber"


async def test_template_gets_for_instances_group_relationships(device_schema_branch: SchemaBranch) -> None:
    device_template = device_schema_branch.get_template(name=f"Template{TestKind.DEVICE}", duplicate=False)

    member_rel = device_template.get_relationship(name="member_of_groups_for_instances")
    assert member_rel.peer == InfrahubKind.GENERICGROUP
    assert member_rel.kind == RelationshipKind.GENERIC
    assert member_rel.cardinality == RelationshipCardinality.MANY
    assert member_rel.optional is True

    subscriber_rel = device_template.get_relationship(name="subscriber_of_groups_for_instances")
    assert subscriber_rel.peer == InfrahubKind.GENERICGROUP
    assert subscriber_rel.kind == RelationshipKind.GENERIC
    assert subscriber_rel.cardinality == RelationshipCardinality.MANY
    assert subscriber_rel.optional is True


async def test_regular_node_does_not_get_for_instances_relationships(device_schema_branch: SchemaBranch) -> None:
    device = device_schema_branch.get_node(name=TestKind.DEVICE, duplicate=False)
    assert "member_of_groups" in device.relationship_names
    assert "subscriber_of_groups" in device.relationship_names
    assert "member_of_groups_for_instances" not in device.relationship_names
    assert "subscriber_of_groups_for_instances" not in device.relationship_names


@dataclass(frozen=True)
class ParentTemplateFieldsTestCase:
    name: str
    human_friendly_id: list[str] | None
    uniqueness_constraints: list[list[str]] | None
    expected_error: str


PARENT_TEMPLATE_FIELDS_TEST_CASES = [
    ParentTemplateFieldsTestCase(
        name="human_friendly_id_missing",
        human_friendly_id=None,
        uniqueness_constraints=[["template_name__value"]],
        expected_error=f"^Template{TestKind.PHYSICAL_INTERFACE} has no human_friendly_id$",
    ),
    ParentTemplateFieldsTestCase(
        name="uniqueness_constraints_missing",
        human_friendly_id=["template_name__value"],
        uniqueness_constraints=None,
        expected_error=f"^Template{TestKind.PHYSICAL_INTERFACE} has no uniqueness_constraints$",
    ),
    ParentTemplateFieldsTestCase(
        name="uniqueness_constraints_empty",
        human_friendly_id=["template_name__value"],
        uniqueness_constraints=[],
        expected_error=f"^Template{TestKind.PHYSICAL_INTERFACE} has no uniqueness_constraints$",
    ),
]


@pytest.mark.parametrize(
    "test_case",
    [pytest.param(tc, id=tc.name) for tc in PARENT_TEMPLATE_FIELDS_TEST_CASES],
)
async def test_template_parent_relationship_requires_hfid_and_uniqueness_constraints(
    test_case: ParentTemplateFieldsTestCase,
) -> None:
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=SchemaRoot(**core_models).merge(schema=DEVICE_SCHEMA))
    schema_branch.process()

    template_kind = f"Template{TestKind.PHYSICAL_INTERFACE}"
    template = schema_branch.get_template(name=template_kind, duplicate=True)
    template.human_friendly_id = test_case.human_friendly_id
    template.uniqueness_constraints = test_case.uniqueness_constraints
    schema_branch.set(name=template_kind, schema=template)

    with pytest.raises(ValueError, match=test_case.expected_error):
        schema_branch.add_relationships_to_template(
            node=schema_branch.get_node(name=TestKind.PHYSICAL_INTERFACE, duplicate=False)
        )
