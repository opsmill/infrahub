"""A schema migration reads the schema of its kinds from the schemas it is given, not from the schema of its branch.

The default branch holds nodes of two kinds with the same definition and the same data. Its schema holds the first
kind, `GivenCar`, and not the second, `GivenVehicle`, as when another branch renamed the kind. Each case runs the same
migration for both kinds and expects the same data for both.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.constants import (
    GLOBAL_BRANCH_NAME,
    BranchSupportType,
    RelationshipCardinality,
    RelationshipKind,
    SchemaPathType,
)
from infrahub.core.migrations import MIGRATION_MAP
from infrahub.core.migrations.schema.models import SchemaApplyMigrationData
from infrahub.core.models import SchemaUpdateMigrationInfo
from infrahub.core.node import Node
from infrahub.core.path import SchemaPath
from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.schema.definitions.core.template import core_object_component_template, core_object_template
from infrahub.core.schema_change.migration_recorder import NoRecordMigrationRecorder
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from tests.component.core.migrations.schema.schema_load_helpers import build_migration_runner

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

CAR_KIND = "GivenCar"
VEHICLE_KIND = "GivenVehicle"
ASSET_KIND = "GivenAsset"
TAGGED_KIND = "GivenTagged"
PERSON_KIND = "GivenPerson"

NODE = "node"
PROFILE = "profile"
TEMPLATE = "template"

ASSET = GenericSchema(
    name="Asset",
    namespace="Given",
    branch=BranchSupportType.AWARE,
    attributes=[AttributeSchema(name="serial", kind="Text", optional=True)],
)
TAGGED = GenericSchema(
    name="Tagged",
    namespace="Given",
    branch=BranchSupportType.AWARE,
    attributes=[AttributeSchema(name="status", kind="Text", default_value="active", optional=True)],
)
PERSON = NodeSchema(
    name="Person",
    namespace="Given",
    branch=BranchSupportType.AWARE,
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
)


def _asset_kind(name: str) -> NodeSchema:
    return NodeSchema(
        name=name,
        namespace="Given",
        branch=BranchSupportType.AWARE,
        inherit_from=[ASSET_KIND],
        generate_profile=True,
        generate_template=True,
        attributes=[
            AttributeSchema(name="name", kind="Text", unique=True),
            AttributeSchema(name="color", kind="Text", optional=True),
            AttributeSchema(name="nbr_seats", kind="Number", optional=True),
            AttributeSchema(name="is_electric", kind="Boolean", optional=True),
        ],
        relationships=[
            RelationshipSchema(
                name="owner",
                kind=RelationshipKind.GENERIC,
                peer=PERSON_KIND,
                identifier=f"given{name.lower()}__owner",
                cardinality=RelationshipCardinality.ONE,
                optional=True,
                branch=BranchSupportType.AWARE,
            )
        ],
    )


@dataclass(frozen=True)
class NodeData:
    labels: frozenset[str]
    """The labels of the active vertex of the node, with the name of the second kind replaced by the name of the first."""
    attributes: dict[str, Any]
    """The value of each active attribute of the node, by attribute name."""
    relationships: frozenset[str]
    """The identifiers of the active relationships of the node, with the same replacement as the labels."""
    unindexed_attributes: frozenset[str] = frozenset()
    """The names of the active attributes whose value is stored without an index, as the value of a large text is."""


@dataclass
class GivenSchemaData:
    schema_without_vehicle: SchemaBranch
    """The schema that the default branch holds while the migrations run."""
    schema_with_vehicle: SchemaBranch
    node_ids: dict[str, dict[str, str]]
    """The ID of the node, the profile node and the template node of each of the two kinds."""


def _give_ids(schema: SchemaBranch) -> None:
    """Give an ID to each kind and attribute, as a schema read from the database has, so that a rename is found."""
    for kind in (ASSET_KIND, TAGGED_KIND, CAR_KIND, VEHICLE_KIND):
        if not schema.has(name=kind):
            continue
        node_schema = schema.get(name=kind, duplicate=True)
        node_schema.id = f"{kind}-id"
        for attribute in node_schema.attributes:
            attribute.id = attribute.id or f"{kind}-{attribute.name}-id"
        schema.set(name=kind, schema=node_schema)


@pytest.fixture
async def given_schema_data(db: InfrahubDatabase, default_branch: Branch, node_group_schema: None) -> GivenSchemaData:
    main = default_branch.name
    registry.schema.register_schema(
        schema=SchemaRoot(generics=[core_object_template, core_object_component_template]), branch=main
    )
    registry.schema.register_schema(
        schema=SchemaRoot(generics=[ASSET, TAGGED], nodes=[PERSON, _asset_kind(name="Car")]).duplicate(), branch=main
    )
    schema_without_vehicle = registry.schema.get_schema_branch(name=main).duplicate()
    _give_ids(schema=schema_without_vehicle)
    registry.schema.register_schema(schema=SchemaRoot(nodes=[_asset_kind(name="Vehicle")]), branch=main)
    schema_with_vehicle = registry.schema.get_schema_branch(name=main).duplicate()
    _give_ids(schema=schema_with_vehicle)

    person = await Node.init(db=db, schema=PERSON_KIND, branch=default_branch)
    await person.new(db=db, name="John")
    await person.save(db=db)
    node_ids: dict[str, dict[str, str]] = {}
    for kind in (CAR_KIND, VEHICLE_KIND):
        node = await Node.init(db=db, schema=kind, branch=default_branch)
        await node.new(db=db, name="accord", color="red", nbr_seats=5, is_electric=False, serial="S1", owner=person)
        await node.save(db=db)
        profile = await Node.init(db=db, schema=f"Profile{kind}", branch=default_branch)
        await profile.new(db=db, profile_name="profile", color="black", nbr_seats=4, serial="P1")
        await profile.save(db=db)
        template = await Node.init(db=db, schema=f"Template{kind}", branch=default_branch)
        await template.new(db=db, template_name="template", color="white", nbr_seats=2, serial="T1")
        await template.save(db=db)
        node_ids[kind] = {NODE: node.get_id(), PROFILE: profile.get_id(), TEMPLATE: template.get_id()}

    registry.schema.set_schema_branch(name=main, schema=schema_without_vehicle.duplicate())
    return GivenSchemaData(
        schema_without_vehicle=schema_without_vehicle, schema_with_vehicle=schema_with_vehicle, node_ids=node_ids
    )


def _as_first_kind(name: str) -> str:
    return name.replace("Vehicle", "Car").replace("vehicle", "car")


async def _read_node_data(db: InfrahubDatabase, node_id: str) -> NodeData | None:
    """Return the data of the node that is active on the default branch, or None when the node is not active."""
    params = {"node_id": node_id, "branches": [registry.default_branch, GLOBAL_BRANCH_NAME]}
    vertices = await db.execute_query(
        query="""
        MATCH (n:Node {uuid: $node_id})-[r:IS_PART_OF]->(:Root)
        WHERE r.branch IN $branches AND r.status = "active" AND r.to IS NULL
        RETURN elementId(n) AS vertex_id, labels(n) AS labels
        """,
        params=params,
    )
    if not vertices:
        return None
    assert len(vertices) == 1
    params["vertex_id"] = vertices[0]["vertex_id"]
    attributes = await db.execute_query(
        query="""
        MATCH (n:Node)-[r1:HAS_ATTRIBUTE]->(a:Attribute)-[r2:HAS_VALUE]->(av)
        WHERE elementId(n) = $vertex_id
        AND all(r IN [r1, r2] WHERE r.branch IN $branches AND r.status = "active" AND r.to IS NULL)
        RETURN a.name AS name, av.value AS value, av:AttributeValueIndexed AS is_indexed
        """,
        params=params,
    )
    relationships = await db.execute_query(
        query="""
        MATCH (n:Node)-[r:IS_RELATED]-(rel:Relationship)
        WHERE elementId(n) = $vertex_id
        AND r.branch IN $branches AND r.status = "active" AND r.to IS NULL
        RETURN DISTINCT rel.name AS identifier
        """,
        params=params,
    )
    assert len({record["name"] for record in attributes}) == len(attributes)
    return NodeData(
        labels=frozenset(_as_first_kind(label) for label in vertices[0]["labels"]),
        attributes={record["name"]: record["value"] for record in attributes},
        relationships=frozenset(_as_first_kind(record["identifier"]) for record in relationships),
        unindexed_attributes=frozenset(record["name"] for record in attributes if not record["is_indexed"]),
    )


async def _read_kind_data(db: InfrahubDatabase, node_ids: dict[str, str]) -> dict[str, NodeData | None]:
    return {role: await _read_node_data(db=db, node_id=node_id) for role, node_id in node_ids.items()}


BASE: dict[str, NodeData | None] = {
    NODE: NodeData(
        labels=frozenset({"Node", "CoreNode", ASSET_KIND, CAR_KIND}),
        attributes={
            "display_label": "NULL",
            "human_friendly_id": '["accord"]',
            "name": "accord",
            "color": "red",
            "nbr_seats": 5,
            "is_electric": False,
            "serial": "S1",
        },
        relationships=frozenset({"givencar__owner"}),
    ),
    PROFILE: NodeData(
        labels=frozenset({"Node", "CoreNode", "LineageSource", "CoreProfile", "ProfileGivenCar"}),
        attributes={
            "display_label": "profile",
            "human_friendly_id": '["profile"]',
            "profile_name": "profile",
            "profile_priority": 1000,
            "color": "black",
            "nbr_seats": 4,
            "is_electric": "NULL",
            "serial": "P1",
        },
        relationships=frozenset(),
    ),
    TEMPLATE: NodeData(
        labels=frozenset(
            {"Node", "CoreNode", "LineageSource", "CoreObjectTemplate", "TemplateGivenAsset", "TemplateGivenCar"}
        ),
        attributes={
            "display_label": "template",
            "human_friendly_id": '["template"]',
            "template_name": "template",
            "color": "white",
            "nbr_seats": 2,
            "is_electric": "NULL",
            "serial": "T1",
        },
        relationships=frozenset(),
    ),
}


def _base(role: str) -> NodeData:
    data = BASE[role]
    assert data is not None
    return data


def _with_attributes(role: str, without: tuple[str, ...] = (), **added: Any) -> NodeData:
    data = _base(role)
    kept = {name: value for name, value in data.attributes.items() if name not in without}
    return replace(data, attributes={**kept, **added})


def _with_labels(role: str, removed: str, added: str) -> NodeData:
    data = _base(role)
    return replace(data, labels=(data.labels - {removed}) | {added})


def _on_every_role(without: tuple[str, ...] = (), **added: Any) -> dict[str, NodeData | None]:
    return {role: _with_attributes(role, without=without, **added) for role in (NODE, PROFILE, TEMPLATE)}


def _replace_attribute(schema: SchemaBranch, kind: str, name: str, changes: dict[str, Any]) -> None:
    node_schema = schema.get(name=kind)
    attribute = node_schema.get_attribute(name=name)
    for property_name, value in changes.items():
        setattr(attribute, property_name, value)
    schema.set(name=kind, schema=node_schema)


def _attribute_path(kind: str, name: str, property_name: str | None = None) -> SchemaPath:
    return SchemaPath(
        path_type=SchemaPathType.ATTRIBUTE, schema_kind=kind, field_name=name, property_name=property_name
    )


def _remove_kind(schema: SchemaBranch, kind: str) -> SchemaPath:
    schema.delete(name=kind)
    return SchemaPath(path_type=SchemaPathType.NODE, schema_kind=kind)


def _add_mileage(schema: SchemaBranch, kind: str) -> SchemaPath:
    node_schema = schema.get(name=kind)
    node_schema.attributes.append(AttributeSchema(name="mileage", kind="Number", optional=True))
    schema.set(name=kind, schema=node_schema)
    return _attribute_path(kind=kind, name="mileage")


def _remove_attribute(schema: SchemaBranch, kind: str, name: str) -> SchemaPath:
    node_schema = schema.get(name=kind)
    node_schema.attributes = [attribute for attribute in node_schema.attributes if attribute.name != name]
    schema.set(name=kind, schema=node_schema)
    return _attribute_path(kind=kind, name=name)


def _remove_is_electric(schema: SchemaBranch, kind: str) -> SchemaPath:
    return _remove_attribute(schema=schema, kind=kind, name="is_electric")


def _inherit_tagged(schema: SchemaBranch, kind: str) -> SchemaPath:
    node_schema = schema.get_node(name=kind)
    node_schema.inherit_from = [*node_schema.inherit_from, TAGGED_KIND]
    schema.set(name=kind, schema=node_schema)
    return SchemaPath(path_type=SchemaPathType.NODE, schema_kind=kind)


def _rename_kind(schema: SchemaBranch, kind: str, property_name: str, value: str) -> SchemaPath:
    node_schema = schema.get(name=kind)
    schema.delete(name=kind)
    setattr(node_schema, property_name, value)
    schema.set(name=node_schema.kind, schema=node_schema)
    return SchemaPath(
        path_type=SchemaPathType.NODE,
        schema_kind=node_schema.kind,
        field_name=property_name,
        property_name=property_name,
    )


def _rename_to_mk2(schema: SchemaBranch, kind: str) -> SchemaPath:
    return _rename_kind(schema=schema, kind=kind, property_name="name", value=f"{kind.removeprefix('Given')}Mk2")


def _move_to_stock_namespace(schema: SchemaBranch, kind: str) -> SchemaPath:
    return _rename_kind(schema=schema, kind=kind, property_name="namespace", value="Stock")


def _remove_owner(schema: SchemaBranch, kind: str) -> SchemaPath:
    node_schema = schema.get(name=kind)
    node_schema.relationships = [rel for rel in node_schema.relationships if rel.name != "owner"]
    schema.set(name=kind, schema=node_schema)
    return SchemaPath(path_type=SchemaPathType.RELATIONSHIP, schema_kind=kind, field_name="owner")


def _add_color_to_uniqueness_constraints(schema: SchemaBranch, kind: str) -> SchemaPath:
    node_schema = schema.get(name=kind)
    node_schema.uniqueness_constraints = [*(node_schema.uniqueness_constraints or []), ["color__value"]]
    schema.set(name=kind, schema=node_schema)
    return SchemaPath(
        path_type=SchemaPathType.NODE,
        schema_kind=kind,
        field_name="uniqueness_constraints",
        property_name="uniqueness_constraints",
    )


def _rename_color(schema: SchemaBranch, kind: str) -> SchemaPath:
    _replace_attribute(schema=schema, kind=kind, name="color", changes={"name": "colour"})
    return _attribute_path(kind=kind, name="colour", property_name="name")


def _make_color_a_text_area(schema: SchemaBranch, kind: str) -> SchemaPath:
    _replace_attribute(schema=schema, kind=kind, name="color", changes={"kind": "TextArea"})
    return _attribute_path(kind=kind, name="color", property_name="kind")


def _make_color_mandatory(schema: SchemaBranch, kind: str) -> SchemaPath:
    _replace_attribute(schema=schema, kind=kind, name="color", changes={"optional": False})
    return _attribute_path(kind=kind, name="color", property_name="optional")


def _make_nbr_seats_read_only(schema: SchemaBranch, kind: str) -> SchemaPath:
    _replace_attribute(schema=schema, kind=kind, name="nbr_seats", changes={"read_only": True})
    return _attribute_path(kind=kind, name="nbr_seats", property_name="read_only")


def _make_color_unique(schema: SchemaBranch, kind: str) -> SchemaPath:
    _replace_attribute(schema=schema, kind=kind, name="color", changes={"unique": True})
    return _attribute_path(kind=kind, name="color", property_name="unique")


@dataclass(frozen=True, kw_only=True)
class GivenSchemaCase:
    name: str
    migration_name: str
    change: Callable[[SchemaBranch, str], SchemaPath]
    """Change the kind in the schema and return the schema path of the migration."""
    expected: dict[str, NodeData | None]
    """The data of the node, its profile and its template after the migration, for both kinds."""
    migrated_kinds: tuple[str, ...] = ()
    """The kinds that the nodes carry after the migration, when they are not the kinds they had before."""


KIND_CASES = [
    GivenSchemaCase(
        name="node_remove",
        migration_name="node.remove",
        change=_remove_kind,
        expected={NODE: None, PROFILE: BASE[PROFILE], TEMPLATE: BASE[TEMPLATE]},
    ),
    GivenSchemaCase(
        name="attribute_add",
        migration_name="node.attribute.add",
        change=_add_mileage,
        expected=_on_every_role(mileage="NULL"),
    ),
    GivenSchemaCase(
        name="attribute_remove",
        migration_name="node.attribute.remove",
        change=_remove_is_electric,
        expected=_on_every_role(without=("is_electric",)),
    ),
    GivenSchemaCase(
        name="inherit_from_update",
        migration_name="node.inherit_from.update",
        change=_inherit_tagged,
        expected={
            NODE: replace(_with_attributes(NODE, status="active"), labels=_base(NODE).labels | {TAGGED_KIND}),
            PROFILE: _with_attributes(PROFILE, status="active"),
            TEMPLATE: replace(
                _with_attributes(TEMPLATE, status="active"), labels=_base(TEMPLATE).labels | {"TemplateGivenTagged"}
            ),
        },
    ),
    GivenSchemaCase(
        name="name_update",
        migration_name="node.name.update",
        change=_rename_to_mk2,
        expected={
            NODE: _with_labels(NODE, removed=CAR_KIND, added="GivenCarMk2"),
            PROFILE: _with_labels(PROFILE, removed="ProfileGivenCar", added="ProfileGivenCarMk2"),
            TEMPLATE: _with_labels(TEMPLATE, removed="TemplateGivenCar", added="TemplateGivenCarMk2"),
        },
    ),
    GivenSchemaCase(
        name="namespace_update",
        migration_name="node.namespace.update",
        change=_move_to_stock_namespace,
        expected={
            NODE: _with_labels(NODE, removed=CAR_KIND, added="StockCar"),
            PROFILE: _with_labels(PROFILE, removed="ProfileGivenCar", added="ProfileStockCar"),
            TEMPLATE: _with_labels(TEMPLATE, removed="TemplateGivenCar", added="TemplateStockCar"),
        },
    ),
    GivenSchemaCase(
        name="relationship_remove",
        migration_name="node.relationship.remove",
        change=_remove_owner,
        expected={
            NODE: replace(_base(NODE), relationships=frozenset()),
            PROFILE: BASE[PROFILE],
            TEMPLATE: BASE[TEMPLATE],
        },
    ),
    GivenSchemaCase(
        name="uniqueness_constraints_update",
        migration_name="node.uniqueness_constraints.update",
        change=_add_color_to_uniqueness_constraints,
        expected={NODE: BASE[NODE], PROFILE: _with_attributes(PROFILE, without=("color",)), TEMPLATE: BASE[TEMPLATE]},
    ),
    GivenSchemaCase(
        name="attribute_name_update",
        migration_name="attribute.name.update",
        change=_rename_color,
        expected={
            NODE: _with_attributes(NODE, without=("color",), colour="red"),
            PROFILE: _with_attributes(PROFILE, without=("color",), colour="black"),
            TEMPLATE: _with_attributes(TEMPLATE, without=("color",), colour="white"),
        },
    ),
    GivenSchemaCase(
        name="attribute_kind_update",
        migration_name="attribute.kind.update",
        change=_make_color_a_text_area,
        expected={
            role: replace(_base(role), unindexed_attributes=frozenset({"color"})) for role in (NODE, PROFILE, TEMPLATE)
        },
    ),
    GivenSchemaCase(
        name="attribute_optional_update",
        migration_name="attribute.optional.update",
        change=_make_color_mandatory,
        expected=BASE,
    ),
    GivenSchemaCase(
        name="attribute_read_only_update",
        migration_name="attribute.read_only.update",
        change=_make_nbr_seats_read_only,
        expected={
            NODE: BASE[NODE],
            PROFILE: _with_attributes(PROFILE, without=("nbr_seats",)),
            TEMPLATE: _with_attributes(TEMPLATE, without=("nbr_seats",)),
        },
    ),
    GivenSchemaCase(
        name="attribute_unique_update",
        migration_name="attribute.unique.update",
        change=_make_color_unique,
        expected={
            NODE: BASE[NODE],
            PROFILE: _with_attributes(PROFILE, without=("color",)),
            TEMPLATE: _with_attributes(TEMPLATE, without=("color",)),
        },
    ),
]


def _twin_kinds(kind: str) -> list[str]:
    return [kind, f"Profile{kind}", f"Template{kind}"]


async def _run_migration(
    db: InfrahubDatabase,
    branch: Branch,
    previous_schema: SchemaBranch,
    kind: str,
    case: GivenSchemaCase,
    register_new_schema: bool,
    through_json: bool = False,
) -> None:
    """Run the migration of the case for `kind`, with schemas built from `previous_schema`.

    With `through_json`, the migrations receive their payload rebuilt from JSON, as a task worker does.
    """
    new_schema = previous_schema.duplicate()
    schema_path = case.change(new_schema, kind)
    new_schema.process()
    if register_new_schema:
        registry.schema.set_schema_branch(name=branch.name, schema=new_schema.duplicate())

    data = SchemaApplyMigrationData(
        branch=branch,
        previous_schema=previous_schema,
        new_schema=new_schema,
        migrations=[SchemaUpdateMigrationInfo(path=schema_path, migration_name=case.migration_name)],
        at=Timestamp(),
    )
    if through_json:
        data = SchemaApplyMigrationData.model_validate_json(data.model_dump_json())

    errors = await build_migration_runner(db=db, recorder=NoRecordMigrationRecorder()).run(data=data)

    assert errors == []
    await verify_graph(db=db, kinds=[*_twin_kinds(kind), *_twin_kinds(schema_path.schema_kind)])


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in KIND_CASES])
async def test_migration_of_a_kind_that_only_its_given_schemas_hold_gives_the_data_of_a_kind_the_branch_holds(
    db: InfrahubDatabase, default_branch: Branch, given_schema_data: GivenSchemaData, case: GivenSchemaCase
) -> None:
    assert not registry.schema.get_schema_branch(name=default_branch.name).has(name=VEHICLE_KIND)

    await _run_migration(
        db=db,
        branch=default_branch,
        previous_schema=given_schema_data.schema_with_vehicle.duplicate(),
        kind=VEHICLE_KIND,
        case=case,
        register_new_schema=False,
    )
    vehicle_data = await _read_kind_data(db=db, node_ids=given_schema_data.node_ids[VEHICLE_KIND])
    assert not registry.schema.get_schema_branch(name=default_branch.name).has(name=VEHICLE_KIND)

    await _run_migration(
        db=db,
        branch=default_branch,
        previous_schema=given_schema_data.schema_without_vehicle.duplicate(),
        kind=CAR_KIND,
        case=case,
        register_new_schema=True,
    )
    car_data = await _read_kind_data(db=db, node_ids=given_schema_data.node_ids[CAR_KIND])

    assert car_data == case.expected
    assert vehicle_data == case.expected


def test_every_migration_has_a_case_with_a_kind_that_only_its_given_schemas_hold() -> None:
    covered = {case.migration_name for case in KIND_CASES}
    uncovered = sorted(
        migration_name
        for migration_name, migration_class in MIGRATION_MAP.items()
        if migration_class is not None and migration_name not in covered
    )
    assert uncovered == []


def _remove_serial(schema: SchemaBranch, kind: str) -> SchemaPath:
    return _remove_attribute(schema=schema, kind=kind, name="serial")


def _add_warranty(schema: SchemaBranch, kind: str) -> SchemaPath:
    generic_schema = schema.get(name=kind)
    generic_schema.attributes.append(AttributeSchema(name="warranty", kind="Text", optional=True))
    schema.set(name=kind, schema=generic_schema)
    return _attribute_path(kind=kind, name="warranty")


def _make_serial_read_only(schema: SchemaBranch, kind: str) -> SchemaPath:
    _replace_attribute(schema=schema, kind=kind, name="serial", changes={"read_only": True})
    return _attribute_path(kind=kind, name="serial", property_name="read_only")


GENERIC_CASES = [
    GivenSchemaCase(
        name="attribute_remove",
        migration_name="node.attribute.remove",
        change=_remove_serial,
        expected=_on_every_role(without=("serial",)),
    ),
    GivenSchemaCase(
        name="attribute_add",
        migration_name="node.attribute.add",
        change=_add_warranty,
        expected=_on_every_role(warranty="NULL"),
    ),
    GivenSchemaCase(
        name="attribute_read_only_update",
        migration_name="attribute.read_only.update",
        change=_make_serial_read_only,
        expected={
            NODE: BASE[NODE],
            PROFILE: _with_attributes(PROFILE, without=("serial",)),
            TEMPLATE: BASE[TEMPLATE],
        },
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in GENERIC_CASES])
async def test_migration_of_a_generic_changes_the_nodes_of_a_kind_that_only_its_given_schemas_list_as_inheriting(
    db: InfrahubDatabase, default_branch: Branch, given_schema_data: GivenSchemaData, case: GivenSchemaCase
) -> None:
    branch_schema = registry.schema.get_schema_branch(name=default_branch.name)
    assert branch_schema.get_generic(name=ASSET_KIND, duplicate=False).used_by == [CAR_KIND]
    given_schema = given_schema_data.schema_with_vehicle.duplicate()
    assert given_schema.get_generic(name=ASSET_KIND, duplicate=False).used_by == [CAR_KIND, VEHICLE_KIND]

    await _run_migration(
        db=db,
        branch=default_branch,
        previous_schema=given_schema,
        kind=ASSET_KIND,
        case=case,
        register_new_schema=False,
    )

    assert await _read_kind_data(db=db, node_ids=given_schema_data.node_ids[CAR_KIND]) == case.expected
    assert await _read_kind_data(db=db, node_ids=given_schema_data.node_ids[VEHICLE_KIND]) == case.expected
    await verify_graph(db=db, kinds=[*_twin_kinds(CAR_KIND), *_twin_kinds(VEHICLE_KIND)])


@dataclass(frozen=True, kw_only=True)
class JsonPayloadCase:
    name: str
    kind: str
    migration: GivenSchemaCase


JSON_PAYLOAD_CASES = [
    JsonPayloadCase(
        name="relationship_remove_on_a_kind",
        kind=VEHICLE_KIND,
        migration=next(case for case in KIND_CASES if case.name == "relationship_remove"),
    ),
    JsonPayloadCase(
        name="attribute_remove_on_a_generic",
        kind=ASSET_KIND,
        migration=next(case for case in GENERIC_CASES if case.name == "attribute_remove"),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in JSON_PAYLOAD_CASES])
async def test_migration_reads_its_given_schemas_from_a_payload_rebuilt_from_json(
    db: InfrahubDatabase, default_branch: Branch, given_schema_data: GivenSchemaData, case: JsonPayloadCase
) -> None:
    await _run_migration(
        db=db,
        branch=default_branch,
        previous_schema=given_schema_data.schema_with_vehicle.duplicate(),
        kind=case.kind,
        case=case.migration,
        register_new_schema=False,
        through_json=True,
    )

    assert not registry.schema.get_schema_branch(name=default_branch.name).has(name=VEHICLE_KIND)
    vehicle_data = await _read_kind_data(db=db, node_ids=given_schema_data.node_ids[VEHICLE_KIND])
    assert vehicle_data == case.migration.expected
