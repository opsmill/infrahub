import pytest
from infrahub_sdk.uuidt import UUIDT

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import (
    BranchSupportType,
    DiffAction,
    InfrahubKind,
    MetadataOptions,
    RelationshipCardinality,
    RelationshipKind,
)
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.query.node import NodeListGetAttributeQuery, NodeListGetInfoQuery
from infrahub.core.query.relationship import RelationshipGetPeerQuery
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.core.utils import count_relationships, get_paths_between_nodes
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import ValidationError
from infrahub.graphql.constants import KIND_GRAPHQL_FIELD_NAME
from infrahub.profiles.data_reader import ProfileDataReader
from infrahub.profiles.node_applier import NodeProfilesApplier
from tests.helpers.db_query_counter import CountingInfrahubDatabase


async def test_node_init(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema, first_account: Node
) -> None:
    obj = await Node.init(db=db, schema=criticality_schema)
    await obj.new(db=db, name="low", level=4)

    assert obj.name.value == "low"
    assert obj.label.value == "Low"
    assert obj.level.value == 4
    assert obj.description.value is None
    assert obj.color.value == "#444444"
    assert obj.is_true.value is True
    assert obj.is_false.value is False

    obj = await Node.init(db=db, schema=criticality_schema)
    await obj.new(
        db=db,
        name="medium",
        label="MED",
        level=3,
        description="My desc",
        is_true=False,
        is_false=True,
        color="#333333",
    )

    assert obj.name.value == "medium"
    assert obj.label.value == "MED"
    assert obj.level.value == 3
    assert obj.description.value == "My desc"
    assert obj.color.value == "#333333"
    assert obj.is_true.value is False
    assert obj.is_false.value is True

    obj = await Node.init(db=db, schema=criticality_schema)
    await obj.new(db=db, name="medium_high", level=3, description="My desc", _source=first_account)

    assert obj.name.value == "medium_high"
    assert obj.label.value == "Medium High"
    assert obj.level.value == 3
    assert obj.description.value == "My desc"
    assert obj._source == first_account


async def test_node_init_schema_name(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    registry.schema.set(name="TestCriticality", schema=criticality_schema)
    obj = await Node.init(db=db, schema="TestCriticality")
    await obj.new(db=db, name="low", level=4)

    assert obj.name.value == "low"
    assert obj.name.is_default is False
    assert obj.level.value == 4
    assert obj.level.is_default is False
    assert obj.description.value is None
    assert obj.color.value == "#444444"
    assert obj.color.is_default is True


async def test_node_init_id(db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema) -> None:
    registry.schema.set(name="TestCriticality", schema=criticality_schema)

    uuid1 = str(UUIDT())
    obj = await Node.init(db=db, schema="TestCriticality")
    await obj.new(db=db, id=uuid1, name="low", level=4)

    assert obj.id == uuid1
    assert obj._existing is False


async def test_node_init_id_conflict(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    registry.schema.set(name="TestCriticality", schema=criticality_schema)

    uuid1 = str(UUIDT())
    obj1 = await Node.init(db=db, schema="TestCriticality")
    await obj1.new(db=db, id=uuid1, name="low", level=4)
    await obj1.save(db=db)

    with pytest.raises(ValidationError) as exc:
        obj2 = await Node.init(db=db, schema="TestCriticality")
        await obj2.new(db=db, id=uuid1, name="high", level=4)

    assert "already in use" in str(exc.value)


async def test_node_init_invalid_id(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    registry.schema.set(name="TestCriticality", schema=criticality_schema)

    obj = await Node.init(db=db, schema="TestCriticality")
    with pytest.raises(ValidationError) as exc:
        await obj.new(db=db, id="not-a-uuid", name="low", level=4)

    assert "UUID" in str(exc.value)


async def test_node_init_mandatory_missing(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    obj = await Node.init(db=db, schema=criticality_schema)

    with pytest.raises(ValidationError) as exc:
        await obj.new(db=db, level=4)

    assert "mandatory" in str(exc.value)


async def test_node_init_mandatory_field_null(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    obj = await Node.init(db=db, schema=criticality_schema)

    with pytest.raises(ValidationError) as direct_exc:
        await obj.new(db=db, name=None, level=4)

    with pytest.raises(ValidationError) as dict_exc:
        await obj.new(db=db, name={"value": None}, level=4)

    assert "A value must be provided for name at name" in str(direct_exc.value)
    assert "A value must be provided for name at name" in str(dict_exc.value)


async def test_node_init_invalid_attribute(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    obj = await Node.init(db=db, schema=criticality_schema)

    await obj.new(db=db, name="low", level=4, notvalid=False)
    await obj.save(db=db)

    node = await NodeManager.get_one(db=db, id=obj.id)

    assert node.name.value == "low"
    assert node.level.value == 4
    assert not hasattr(node, "notvalid")


async def test_node_init_invalid_value(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    obj = await Node.init(db=db, schema=criticality_schema)
    with pytest.raises(ValidationError) as exc:
        await obj.new(db=db, name="low", level="notanint")

    assert "notanint is not a valid Number at level" in str(exc.value)

    obj = await Node.init(db=db, schema=criticality_schema)
    with pytest.raises(ValidationError) as exc:
        await obj.new(db=db, name=False, level=3)

    assert "False is not a valid Text at name" in str(exc.value)


async def test_node_default_value(db: InfrahubDatabase, default_branch: Branch) -> None:
    SCHEMA = {
        "name": "OneOfEachKind",
        "namespace": "Test",
        "default_filter": "name__value",
        "branch": BranchSupportType.AWARE.value,
        "attributes": [
            {"name": "name", "kind": "Text", "unique": True},
            {"name": "myint", "kind": "Number"},
            {"name": "myint_default", "kind": "Number", "default_value": 10},
            {"name": "mystr", "kind": "Text"},
            {"name": "mystr_default", "kind": "Text", "default_value": "test"},
            {"name": "mybool", "kind": "Boolean"},
            {"name": "mybool_default", "kind": "Boolean", "default_value": True},
            {"name": "mybool_default_false", "kind": "Boolean", "default_value": False},
        ],
    }

    node_schema = NodeSchema(**SCHEMA)
    registry.schema.set(name=node_schema.kind, schema=node_schema)

    obj = await Node.init(db=db, schema=node_schema)
    await obj.new(db=db, name="test01", myint=100, mybool=False, mystr="test02")

    assert obj.name.value == "test01"
    assert obj.myint.value == 100
    assert obj.myint_default.value == 10
    assert obj.mystr.value == "test02"
    assert obj.mystr_default.value == "test"
    assert obj.mybool.value is False
    assert obj.mybool_default.value is True
    assert obj.mybool_default_false.value is False


@pytest.mark.parametrize(
    "display_label,expected",
    [
        ("firstname__value", "John"),
        ("{{ firstname__value }} {{ age__value }}", "John 99"),
        ("{{ firstname__value }} {{ color__value.value }}", "John red"),
        ("color__value", "red"),
        ("{{ firstname__value }} {{ height__value.value }}", "John 170"),
        ("height__value", "170"),
    ],
)
async def test_display_label(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch, display_label: str, expected: str
) -> None:
    schema_01 = {
        "name": "Display",
        "namespace": "Test",
        "display_label": display_label,
        "attributes": [
            {"name": "firstname", "kind": "Text"},
            {"name": "lastname", "kind": "Text"},
            {"name": "age", "kind": "Number"},
            {"name": "color", "kind": "Text", "enum": ["blue", "red"], "default_value": "red"},
            {"name": "height", "kind": "Number", "enum": [170, 180], "default_value": 170},
        ],
    }

    kind = f"{schema_01['namespace']}{schema_01['name']}"
    registry.schema.set(name=kind, schema=NodeSchema(**schema_01))
    registry.schema.process_schema_branch(name=default_branch.name)

    node_schema = registry.schema.get_node_schema(name=kind, duplicate=False)

    obj = await Node.init(db=db, schema=node_schema)
    await obj.new(db=db, firstname="John", lastname="Doe", age=99)
    await obj.save(db=db)

    assert obj.has_display_label()
    assert await obj.get_display_label(db=db) == expected

    obj = await NodeManager.get_one(db=db, kind=node_schema.kind, id=obj.id)

    assert obj.has_display_label()
    assert await obj.get_display_label(db=db) == expected


async def test_display_label_unset(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    schema_01 = {
        "name": "Display",
        "namespace": "Test",
        "attributes": [
            {"name": "firstname", "kind": "Text"},
            {"name": "lastname", "kind": "Text"},
            {"name": "age", "kind": "Number"},
            {"name": "color", "kind": "Text", "enum": ["blue", "red"], "default_value": "red"},
            {"name": "height", "kind": "Number", "enum": [170, 180], "default_value": 170},
        ],
    }

    kind = f"{schema_01['namespace']}{schema_01['name']}"
    registry.schema.set(name=kind, schema=NodeSchema(**schema_01))
    registry.schema.process_schema_branch(name=default_branch.name)

    node_schema = registry.schema.get_node_schema(name=kind, duplicate=False)

    obj = await Node.init(db=db, schema=node_schema)
    await obj.new(db=db, firstname="John", lastname="Doe", age=99)
    await obj.save(db=db)

    assert obj.has_display_label()
    assert await obj.get_display_label(db=db) == f"TestDisplay(ID: {obj.id})"

    obj = await NodeManager.get_one(db=db, kind=node_schema.kind, id=obj.id)

    assert obj.has_display_label()
    assert await obj.get_display_label(db=db) == f"TestDisplay(ID: {obj.id})"


async def test_get_hfid(db: InfrahubDatabase, default_branch: Branch, animal_person_schema: SchemaBranch) -> None:
    person_schema = animal_person_schema.get(name="TestPerson")
    dog_schema = animal_person_schema.get(name="TestDog")

    person1 = await Node.init(db=db, schema=person_schema, branch=default_branch)
    await person1.new(db=db, name="Jack")
    await person1.save(db=db)

    dog1 = await Node.init(db=db, schema=dog_schema, branch=default_branch)
    await dog1.new(db=db, name="Rocky", breed="Labrador", owner=person1)
    await dog1.save(db=db)

    assert dog1.has_human_friendly_id()

    assert await dog1.get_hfid(db=db) == ["Jack", "Rocky"]
    assert await dog1.get_hfid(db=db, include_kind=True) == ["TestDog", "Jack", "Rocky"]

    assert await dog1.get_hfid_as_string(db=db) == "Jack__Rocky"
    assert await dog1.get_hfid_as_string(db=db, include_kind=True) == "TestDog__Jack__Rocky"

    dog1 = await NodeManager.get_one(db=db, kind=dog_schema.kind, id=dog1.id)

    assert dog1.has_human_friendly_id()

    assert await dog1.get_hfid(db=db) == ["Jack", "Rocky"]
    assert await dog1.get_hfid(db=db, include_kind=True) == ["TestDog", "Jack", "Rocky"]

    assert await dog1.get_hfid_as_string(db=db) == "Jack__Rocky"
    assert await dog1.get_hfid_as_string(db=db, include_kind=True) == "TestDog__Jack__Rocky"


async def test_get_path_value(db: InfrahubDatabase, default_branch: Branch, animal_person_schema: SchemaBranch) -> None:
    person_schema = animal_person_schema.get(name="TestPerson")
    dog_schema = animal_person_schema.get(name="TestDog")

    person1 = await Node.init(db=db, schema=person_schema, branch=default_branch)
    await person1.new(db=db, name="Jack")
    await person1.save(db=db)

    dog1 = await Node.init(db=db, schema=dog_schema, branch=default_branch)
    await dog1.new(db=db, name="Rocky", breed="Labrador", owner=person1)
    await dog1.save(db=db)

    assert await dog1.get_path_value(db=db, path="name__value") == "Rocky"
    assert await dog1.get_path_value(db=db, path="owner__name__value") == "Jack"

    with pytest.raises(ValueError) as exc:
        assert await person1.get_path_value(db=db, path="animals__name__value")
    assert "path on a relationship of cardinality many" in str(exc.value)

    with pytest.raises(ValueError) as exc:
        assert await dog1.get_path_value(db=db, path="name")
    assert "value of a path without property" in str(exc.value)


async def test_node_init_with_single_relationship(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    car = registry.schema.get(name="TestCar")
    person = registry.schema.get(name="TestPerson")

    p1 = await Node.init(db=db, schema=person)
    await p1.new(db=db, name="John", height=180)

    assert p1.name.value == "John"
    assert p1.height.value == 180
    assert list(await p1.cars.get(db=db)) == []

    await p1.save(db=db)

    c1 = await Node.init(db=db, schema=car)
    await c1.new(db=db, name="volt", nbr_seats=4, is_electric=True, owner=p1)

    assert c1.name.value == "volt"
    assert c1.nbr_seats.value == 4
    assert c1.is_electric.value is True
    assert await c1.owner.get_peer(db=db) == p1

    c2 = await Node.init(db=db, schema=car)
    await c2.new(db=db, name="volt", nbr_seats=4, is_electric=True, owner=p1.id)

    assert c2.name.value == "volt"
    assert c2.nbr_seats.value == 4
    assert c2.is_electric.value is True
    c2_peer = await c2.owner.get_peer(db=db)
    assert c2_peer.id == p1.id


async def test_to_graphql(db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch) -> None:
    car = registry.schema.get(name="TestCar")
    person = registry.schema.get(name="TestPerson")

    p1 = await Node.init(db=db, schema=person)
    await p1.new(db=db, name="John", height=180)
    await p1.save(db=db)

    c1 = await Node.init(db=db, schema=car)
    await c1.new(db=db, name="volt", nbr_seats=4, is_electric=True, owner=p1)
    await c1.save(db=db)

    expected_data = {
        "id": c1.id,
        "nbr_seats": {
            "id": c1.nbr_seats.id,
            "value": 4,
        },
        KIND_GRAPHQL_FIELD_NAME: "TestCar",
    }
    assert await c1.to_graphql(db=db, fields={"nbr_seats": {"value": None}}) == expected_data

    expected_data = {
        "id": c1.id,
        "display_label": "volt #444444",
        "name": {
            "id": c1.name.id,
            "is_protected": False,
        },
        KIND_GRAPHQL_FIELD_NAME: "TestCar",
    }

    assert await c1.to_graphql(db=db, fields={"display_label": None, "name": {"is_protected": None}}) == expected_data


async def test_to_graphql_no_fields(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    car = registry.schema.get(name="TestCar")
    person = registry.schema.get(name="TestPerson")

    p1 = await Node.init(db=db, schema=person)
    await p1.new(db=db, name="John", height=180)
    await p1.save(db=db)

    c1 = await Node.init(db=db, schema=car)
    await c1.new(db=db, name="volt", nbr_seats=4, is_electric=True, owner=p1)
    await c1.save(db=db)

    expected_data = {
        "__typename": "TestCar",
        "color": {
            "__typename": "Text",
            "id": c1.color.id,
            "is_protected": False,
            "owner": None,
            "source": None,
            "value": "#444444",
        },
        "display_label": "volt #444444",
        "id": c1.id,
        "is_electric": {
            "__typename": "Boolean",
            "id": c1.is_electric.id,
            "is_protected": False,
            "owner": None,
            "source": None,
            "value": True,
        },
        "name": {
            "__typename": "Text",
            "id": c1.name.id,
            "is_protected": False,
            "owner": None,
            "source": None,
            "value": "volt",
        },
        "nbr_seats": {
            "__typename": "Number",
            "id": c1.nbr_seats.id,
            "is_protected": False,
            "owner": None,
            "source": None,
            "value": 4,
        },
        "transmission": {
            "__typename": "Text",
            "id": c1.transmission.id,
            "is_protected": False,
            "owner": None,
            "source": None,
        },
        KIND_GRAPHQL_FIELD_NAME: "TestCar",
    }
    assert await c1.to_graphql(db=db) == expected_data


async def test_to_graphql_without_properties(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    car = registry.schema.get(name="TestCar")
    person = registry.schema.get(name="TestPerson")

    p1 = await Node.init(db=db, schema=person)
    await p1.new(db=db, name="John", height=180)
    await p1.save(db=db)

    c1 = await Node.init(db=db, schema=car)
    await c1.new(db=db, name="volt", nbr_seats=4, is_electric=True, owner=p1)
    await c1.save(db=db)

    graphql_data_properties = await c1.to_graphql(db=db, include_properties=True)
    graphql_data_no_properties = await c1.to_graphql(db=db, include_properties=False)
    top_level_keys = [
        "__kind__",
        "__typename",
        "color",
        "display_label",
        "id",
        "is_electric",
        "name",
        "nbr_seats",
        "transmission",
    ]

    assert sorted(graphql_data_properties.keys()) == top_level_keys
    assert sorted(graphql_data_no_properties.keys()) == top_level_keys
    assert sorted(graphql_data_properties["name"].keys()) == [
        "__typename",
        "id",
        "is_protected",
        "owner",
        "source",
        "value",
    ]
    assert sorted(graphql_data_no_properties["name"].keys()) == ["__typename", "id", "value"]


# --------------------------------------------------------------------------
# Create
# --------------------------------------------------------------------------


async def test_node_create_local_attrs(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    obj = await Node.init(db=db, schema=criticality_schema)
    await obj.new(db=db, name="low", level=4)
    await obj.save(db=db)

    assert obj.id
    assert obj.db_id
    assert obj.name.value == "low"
    assert obj.name.id
    assert obj.level.value == 4
    assert obj.level.id
    assert obj.description.value is None
    assert obj.description.id
    assert obj.color.value == "#444444"
    assert obj.color.id
    assert obj.is_true.value is True
    assert obj.is_false.value is False
    assert obj.json_default.value == {"value": "bob"}
    assert obj.json_no_default.value is None

    obj = await Node.init(db=db, schema=criticality_schema)
    await obj.new(
        db=db,
        name="medium",
        level=3,
        description="My desc",
        is_true=False,
        is_false=True,
        color="#333333",
        json_default={"value": {"value": "xxxxx"}},
        json_no_default={"value": {"testing": True}},
    )
    await obj.save(db=db)

    assert obj.id
    assert obj.db_id
    assert obj.name.value == "medium"
    assert obj.name.id
    assert obj.level.value == 3
    assert obj.level.id
    assert obj.description.value == "My desc"
    assert obj.description.id
    assert obj.color.value == "#333333"
    assert obj.color.id
    assert obj.is_true.value is False
    assert obj.is_false.value is True
    assert obj.json_default.value == {"value": "xxxxx"}
    assert obj.json_no_default.value == {"testing": True}


async def test_node_create_attribute_with_source(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema, first_account: Node
) -> None:
    obj = await Node.init(db=db, schema=criticality_schema)
    await obj.new(db=db, name="low", level=4, _source=first_account)
    await obj.save(db=db)

    assert obj.id
    assert obj.db_id
    assert obj._source == first_account
    assert obj.name.value == "low"
    assert obj.name.id
    assert obj.name.source_id == first_account.id
    assert obj.level.value == 4
    assert obj.level.id
    assert obj.level.source_id == first_account.id
    assert obj.description.value is None
    assert obj.description.id
    assert obj.description.source_id == first_account.id
    assert obj.color.value == "#444444"
    assert obj.color.id
    assert obj.color.source_id == first_account.id


async def test_node_create_attribute_with_different_sources(
    db: InfrahubDatabase,
    default_branch: Branch,
    criticality_schema: NodeSchema,
    first_account: Node,
    second_account: Node,
) -> None:
    obj = await Node.init(db=db, schema=criticality_schema)
    await obj.new(db=db, name={"value": "low", "source": second_account.id}, level=4, _source=first_account)
    await obj.save(db=db)

    assert obj.id
    assert obj.db_id
    assert obj._source == first_account
    assert obj.name.value == "low"
    assert obj.name.id
    assert obj.name.source_id == second_account.id
    assert obj.level.value == 4
    assert obj.level.id
    assert obj.level.source_id == first_account.id
    assert obj.description.value is None
    assert obj.description.id
    assert obj.description.source_id == first_account.id
    assert obj.color.value == "#444444"
    assert obj.color.id
    assert obj.color.source_id == first_account.id


async def test_node_create_attribute_with_owner(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema, first_account: Node
) -> None:
    obj = await Node.init(db=db, schema=criticality_schema)
    await obj.new(db=db, name="low", level=4, _owner=first_account)
    await obj.save(db=db)

    assert obj.id
    assert obj.db_id
    assert obj._owner == first_account
    assert obj.name.value == "low"
    assert obj.name.id
    assert obj.name.owner_id == first_account.id
    assert obj.level.value == 4
    assert obj.level.id
    assert obj.level.owner_id == first_account.id
    assert obj.description.value is None
    assert obj.description.id
    assert obj.description.owner_id == first_account.id
    assert obj.color.value == "#444444"
    assert obj.color.id
    assert obj.color.owner_id == first_account.id


async def test_node_create_attribute_with_different_owner(
    db: InfrahubDatabase,
    default_branch: Branch,
    criticality_schema: NodeSchema,
    first_account: Node,
    second_account: Node,
) -> None:
    obj = await Node.init(db=db, schema=criticality_schema)
    await obj.new(db=db, name={"value": "low", "owner": second_account.id}, level=4, _owner=first_account)
    await obj.save(db=db)

    assert obj.id
    assert obj.db_id
    assert obj._owner == first_account
    assert obj.name.value == "low"
    assert obj.name.id
    assert obj.name.owner_id == second_account.id
    assert obj.level.value == 4
    assert obj.level.id
    assert obj.level.owner_id == first_account.id
    assert obj.description.value is None
    assert obj.description.id
    assert obj.description.owner_id == first_account.id
    assert obj.color.value == "#444444"
    assert obj.color.id
    assert obj.color.owner_id == first_account.id


async def test_node_create_with_single_relationship(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    car = registry.schema.get(name="TestCar")
    person = registry.schema.get(name="TestPerson")

    p1 = await Node.init(db=db, schema=person)
    await p1.new(db=db, name="John", height=180)

    assert p1.name.value == "John"
    assert p1.height.value == 180
    assert list(await p1.cars.get(db=db)) == []

    await p1.save(db=db)

    # Pass entire object for owner
    c1 = await Node.init(db=db, schema=car)
    await c1.new(db=db, name="volt", nbr_seats=4, is_electric=True, owner=p1)
    await c1.save(db=db)

    assert c1.name.value == "volt"
    assert c1.nbr_seats.value == 4
    assert c1.is_electric.value is True
    c1_owner = await c1.owner.get_peer(db=db)
    assert c1_owner.id == p1.id

    paths = await get_paths_between_nodes(
        db=db, source_id=c1.db_id, destination_id=p1.db_id, max_length=2, relationships=["IS_RELATED"]
    )
    assert len(paths) == 1

    # Pass ID of an object for owner
    c2 = await Node.init(db=db, schema=car)
    await c2.new(db=db, name="accord", nbr_seats=5, is_electric=False, owner=p1.id)
    await c2.save(db=db)

    assert c2.name.value == "accord"
    assert c2.nbr_seats.value == 5
    assert c2.is_electric.value is False
    c2_owner = await c2.owner.get_peer(db=db)
    assert c2_owner.id == p1.id

    paths = await get_paths_between_nodes(
        db=db, source_id=c2.db_id, destination_id=p1.db_id, max_length=2, relationships=["IS_RELATED"]
    )
    assert len(paths) == 1

    # Define metadata along object ID for owner
    c3 = await Node.init(db=db, schema=car)
    await c3.new(
        db=db,
        name="smart",
        nbr_seats=2,
        is_electric=True,
        owner={"id": p1.id, "_relation__is_protected": True},
    )
    await c3.save(db=db)

    assert c3.name.value == "smart"
    assert c3.nbr_seats.value == 2
    assert c3.is_electric.value is True
    c3_owner = await c3.owner.get_peer(db=db)
    assert c3_owner.id == p1.id
    rel = await c3.owner.get(db=db)
    assert rel.is_protected is True
    paths = await get_paths_between_nodes(
        db=db, source_id=c3.db_id, destination_id=p1.db_id, max_length=2, relationships=["IS_RELATED"]
    )
    assert len(paths) == 1


async def test_node_create_with_multiple_relationship(
    db: InfrahubDatabase, default_branch: Branch, fruit_tag_schema: SchemaRoot
) -> None:
    fruit = registry.schema.get(name="GardenFruit")
    tag = registry.schema.get(name=InfrahubKind.TAG)

    t1 = await Node.init(db=db, schema=tag)
    await t1.new(db=db, name="tag1")
    await t1.save(db=db)

    t2 = await Node.init(db=db, schema=tag)
    await t2.new(db=db, name="tag2")
    await t2.save(db=db)

    t3 = await Node.init(db=db, schema=tag)
    await t3.new(db=db, name="tag3")
    await t3.save(db=db)

    f1 = await Node.init(db=db, schema=fruit)
    await f1.new(db=db, name="apple", tags=[t1, t2, t3])
    await f1.save(db=db)
    assert f1.name.value == "apple"
    assert len(list(await f1.tags.get(db=db))) == 3

    # We should have 2 paths between f1 and t1, t2 & t3
    # First for the relationship, second via the branch
    paths = await get_paths_between_nodes(db=db, source_id=f1.db_id, destination_id=t1.db_id, max_length=2)
    assert len(paths) == 2
    paths = await get_paths_between_nodes(db=db, source_id=f1.db_id, destination_id=t2.db_id, max_length=2)
    assert len(paths) == 2
    paths = await get_paths_between_nodes(db=db, source_id=f1.db_id, destination_id=t3.db_id, max_length=2)
    assert len(paths) == 2


async def test_node_create_with_object_template(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    DUMMY = NodeSchema(
        name="Dummy",
        namespace="Testing",
        generate_template=True,
        attributes=[
            AttributeSchema(name="name", kind="Text", unique=True),
        ],
    )

    SIMPLE_DEVICE = NodeSchema(
        name="Device",
        namespace="Testing",
        generate_template=True,
        attributes=[
            AttributeSchema(name="name", kind="Text", unique=True, order_weight=500),
            AttributeSchema(name="manufacturer", kind="Text", order_weight=500),
            AttributeSchema(name="height", kind="Number", order_weight=300),
            AttributeSchema(name="weight", kind="Number", order_weight=1000),
            AttributeSchema(
                name="airflow",
                kind="Text",
                enum=["Front to rear", "Rear to front"],
            ),
        ],
        relationships=[
            RelationshipSchema(
                name="dummy",
                peer="TestingDummy",
                cardinality=RelationshipCardinality.ONE,
                order_weight=5000,
                optional=True,
            )
        ],
    )
    registry.schema.set(name=DUMMY.kind, schema=DUMMY, branch=default_branch.name)
    registry.schema.set(name=SIMPLE_DEVICE.kind, schema=SIMPLE_DEVICE, branch=default_branch.name)
    registry.schema.process_schema_branch(name=default_branch.name)

    template_schema = registry.schema.get(name=f"Template{SIMPLE_DEVICE.kind}", branch=default_branch.name)
    node_schema = registry.schema.get(name=SIMPLE_DEVICE.kind, branch=default_branch.name)

    # Validate that the attributes respect the order_weight defined on the original schema
    template_weights = {
        attr.name: attr.order_weight for attr in template_schema.attributes + template_schema.relationships
    }

    assert "name" not in template_weights
    assert template_weights["manufacturer"] == 10500
    assert template_weights["dummy"] == 15000

    template = await Node.init(db=db, schema=template_schema)
    await template.new(
        db=db,
        template_name="Juniper MX204",
        manufacturer="Juniper",
        height=1,
        weight=8,
        airflow="Front to rear",
    )
    await template.save(db=db)

    device: Node = await Node.init(db=db, schema=node_schema)
    await device.new(db=db, name="par-th2-br01", object_template={"id": template.id})
    await device.save(db=db)

    assert device.id
    assert device.db_id
    assert device.name.value == device.node_changelog.attributes["name"].value == "par-th2-br01"
    assert device.node_changelog.attributes["name"].value_update_status == DiffAction.ADDED
    assert "source" not in device.node_changelog.attributes["name"].properties
    assert device.manufacturer.value == device.node_changelog.attributes["manufacturer"].value == "Juniper"
    assert device.node_changelog.attributes["manufacturer"].value_update_status == DiffAction.ADDED
    assert (
        device.manufacturer.source_id
        == device.node_changelog.attributes["manufacturer"].properties["source"].value
        == template.id
    )
    assert device.height.value == device.node_changelog.attributes["height"].value == 1
    assert device.node_changelog.attributes["height"].value_update_status == DiffAction.ADDED
    assert (
        device.height.source_id == device.node_changelog.attributes["height"].properties["source"].value == template.id
    )
    assert device.weight.value == device.node_changelog.attributes["weight"].value == 8
    assert device.node_changelog.attributes["weight"].value_update_status == DiffAction.ADDED
    assert (
        device.weight.source_id == device.node_changelog.attributes["weight"].properties["source"].value == template.id
    )
    assert device.airflow.value.value == device.node_changelog.attributes["airflow"].value.value == "Front to rear"
    assert device.node_changelog.attributes["airflow"].value_update_status == DiffAction.ADDED
    assert (
        device.airflow.source_id
        == device.node_changelog.attributes["airflow"].properties["source"].value
        == template.id
    )


async def test_node_create_user_timestamp_metadata(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    # Assume test user id for created_by
    test_user_id = "user-123"

    # Create object on default branch
    obj = await Node.init(db=db, schema=criticality_schema)
    await obj.new(db=db, name="low", level=2)
    before_create_default = Timestamp()
    await obj.save(db=db, user_id=test_user_id)
    after_create_default = Timestamp()

    # validate created object on default branch
    assert before_create_default < obj._get_created_at() < after_create_default
    assert obj._get_created_by() == test_user_id
    assert obj._get_updated_at() == obj._get_created_at()
    assert obj._get_updated_by() == test_user_id

    # validate save with no changes does not update updated times
    await obj.save(db=db, user_id="no-change-user")
    assert obj._get_updated_at() == obj._get_created_at()
    assert obj._get_updated_by() == obj._get_created_by()

    # Retrieve node and validate metadata
    retrieved_obj = await NodeManager.get_one(db=db, id=obj.id, include_metadata=MetadataOptions.USER_TIMESTAMPS)
    assert retrieved_obj._get_created_at() == obj._get_created_at()
    assert retrieved_obj._get_created_by() == obj._get_created_by()
    assert retrieved_obj._get_updated_at() == obj._get_updated_at()
    assert retrieved_obj._get_updated_by() == obj._get_updated_by()

    # Create a branch and create another object on the branch
    branch1 = await create_branch(branch_name="branch1", db=db)
    branch_user_id = "user-456"

    obj_branch = await Node.init(db=db, schema=criticality_schema, branch=branch1)
    await obj_branch.new(db=db, name="medium", level=3)
    before_create_branch = Timestamp()
    await obj_branch.save(db=db, user_id=branch_user_id)
    after_create_branch = Timestamp()

    # Validate created object on branch
    assert before_create_branch < obj_branch._get_created_at() < after_create_branch
    assert obj_branch._get_created_by() == branch_user_id
    assert obj_branch._get_updated_at() == obj_branch._get_created_at()
    assert obj_branch._get_updated_by() == branch_user_id

    # Retrieve node from branch and validate metadata
    retrieved_obj_branch = await NodeManager.get_one(
        db=db, id=obj_branch.id, branch=branch1, include_metadata=MetadataOptions.USER_TIMESTAMPS
    )
    assert retrieved_obj_branch._get_created_at() == obj_branch._get_created_at()
    assert retrieved_obj_branch._get_created_by() == obj_branch._get_created_by()
    assert retrieved_obj_branch._get_updated_at() == obj_branch._get_updated_at()
    assert retrieved_obj_branch._get_updated_by() == obj_branch._get_updated_by()


async def test_node_create_with_object_template_with_profile(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    """Test creating a device from a template with profile application."""
    # Define schemas
    DUMMY = NodeSchema(
        name="Dummy",
        namespace="Testing",
        generate_template=True,
        attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    )

    SIMPLE_DEVICE = NodeSchema(
        name="Device",
        namespace="Testing",
        generate_template=True,
        generate_profile=True,
        attributes=[
            AttributeSchema(name="name", kind="Text", unique=True, order_weight=500),
            AttributeSchema(name="manufacturer", kind="Text", order_weight=500),
            AttributeSchema(name="height", kind="Number", order_weight=300),
            AttributeSchema(name="weight", kind="Number", order_weight=1000),
            AttributeSchema(name="airflow", kind="Text", enum=["Front to rear", "Rear to front"], optional=True),
        ],
        relationships=[
            RelationshipSchema(
                name="dummy",
                peer="TestingDummy",
                cardinality=RelationshipCardinality.ONE,
                order_weight=5000,
                optional=True,
            )
        ],
    )

    # Register schemas
    registry.schema.set(name=DUMMY.kind, schema=DUMMY, branch=default_branch.name)
    registry.schema.set(name=SIMPLE_DEVICE.kind, schema=SIMPLE_DEVICE, branch=default_branch.name)
    registry.schema.process_schema_branch(name=default_branch.name)

    # Get generated schemas
    template_schema = registry.schema.get(name=f"Template{SIMPLE_DEVICE.kind}", branch=default_branch.name)
    node_schema = registry.schema.get(name=SIMPLE_DEVICE.kind, branch=default_branch.name)
    profile_schema = registry.schema.get(name=f"Profile{SIMPLE_DEVICE.kind}", branch=default_branch.name)

    # Validate order_weight inheritance
    template_weights = {
        attr.name: attr.order_weight for attr in template_schema.attributes + template_schema.relationships
    }
    assert "name" not in template_weights
    assert template_weights["manufacturer"] == 10500
    assert template_weights["dummy"] == 15000

    # Create profile
    profile = await Node.init(db=db, schema=profile_schema)
    await profile.new(db=db, profile_name="Airflow Rear to Front", airflow="Rear to front")
    await profile.save(db=db)

    # Create template with profile
    template = await Node.init(db=db, schema=template_schema)
    await template.new(db=db, template_name="Juniper MX204", manufacturer="Juniper", height=1, weight=8)
    await template.profiles.update(db=db, data=[profile])
    await template.save(db=db)

    # Apply profile to template
    applier = NodeProfilesApplier(
        db=db, branch=default_branch, profile_data_reader=ProfileDataReader(db=db, branch=default_branch)
    )
    await applier.apply_profiles(node=template)
    await template.save(db=db)
    assert template.airflow.value == "Rear to front"
    assert template.airflow.source_id == profile.id

    # Create device from template
    device = await Node.init(db=db, schema=node_schema)
    await device.new(db=db, name="par-th2-br01", object_template={"id": template.id})
    await device.save(db=db)

    # Verify device attributes
    assert device.id
    assert device.db_id
    assert device.name.value == "par-th2-br01"
    assert device.node_changelog.attributes["name"].value_update_status == DiffAction.ADDED
    assert "source" not in device.node_changelog.attributes["name"].properties

    # Verify template-sourced attributes
    template_attrs = {
        "manufacturer": ("Juniper", template.id),
        "height": (1, template.id),
        "weight": (8, template.id),
    }
    for attr_name, (expected_value, expected_source) in template_attrs.items():
        attr = getattr(device, attr_name)
        changelog_attr = device.node_changelog.attributes[attr_name]
        assert attr.value == changelog_attr.value == expected_value
        assert changelog_attr.value_update_status == DiffAction.ADDED
        assert attr.source_id == changelog_attr.properties["source"].value == expected_source

    # Verify profile-sourced attribute
    assert device.airflow.value.value == "Rear to front"
    assert device.node_changelog.attributes["airflow"].value.value == "Rear to front"
    assert device.node_changelog.attributes["airflow"].value_update_status == DiffAction.ADDED
    assert device.airflow.source_id == profile.id
    assert device.node_changelog.attributes["airflow"].properties["source"].value == profile.id


async def test_node_create_with_object_template_with_profile_and_components(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    """Test creating a node with a template that has a profile and component relationships.

    This test demonstrates that:
    - Device has a component relationship to interfaces
    - Interface templates can have profiles
    - Profiles are applied correctly to interface templates
    """
    # Define schemas
    INTERFACE = NodeSchema(
        name="Interface",
        namespace="Testing",
        generate_template=True,
        generate_profile=True,
        attributes=[
            AttributeSchema(name="name", kind="Text", unique=False, order_weight=500),
            AttributeSchema(name="speed", kind="Number", order_weight=400, optional=True),
            AttributeSchema(name="mtu", kind="Number", order_weight=300, optional=True),
            AttributeSchema(name="enabled", kind="Boolean", default_value=True, optional=True),
        ],
        relationships=[
            RelationshipSchema(
                name="device",
                peer="TestingDevice",
                kind=RelationshipKind.PARENT,
                cardinality=RelationshipCardinality.ONE,
                optional=False,
            ),
        ],
    )

    DEVICE = NodeSchema(
        name="Device",
        namespace="Testing",
        generate_template=True,
        generate_profile=True,
        attributes=[
            AttributeSchema(name="name", kind="Text", unique=True, order_weight=500),
            AttributeSchema(name="manufacturer", kind="Text", order_weight=500, optional=True),
            AttributeSchema(name="model", kind="Text", order_weight=400, optional=True),
            AttributeSchema(name="height", kind="Number", order_weight=300, optional=True),
            AttributeSchema(
                name="airflow",
                kind="Text",
                enum=["Front to rear", "Rear to front"],
                optional=True,
            ),
        ],
        relationships=[
            RelationshipSchema(
                name="interfaces",
                peer="TestingInterface",
                kind=RelationshipKind.COMPONENT,
                cardinality=RelationshipCardinality.MANY,
                optional=True,
            ),
        ],
    )

    registry.schema.set(name=INTERFACE.kind, schema=INTERFACE, branch=default_branch.name)
    registry.schema.set(name=DEVICE.kind, schema=DEVICE, branch=default_branch.name)
    registry.schema.process_schema_branch(name=default_branch.name)

    # Get schemas
    interface_template_schema = registry.schema.get(name=f"Template{INTERFACE.kind}", branch=default_branch.name)
    interface_profile_schema = registry.schema.get(name=f"Profile{INTERFACE.kind}", branch=default_branch.name)
    device_template_schema = registry.schema.get(name=f"Template{DEVICE.kind}", branch=default_branch.name)
    device_profile_schema = registry.schema.get(name=f"Profile{DEVICE.kind}", branch=default_branch.name)

    # Create profiles
    interface_profile = await Node.init(db=db, schema=interface_profile_schema)
    await interface_profile.new(db=db, profile_name="Standard Interface", speed=10000, mtu=9000)
    await interface_profile.save(db=db)

    device_profile = await Node.init(db=db, schema=device_profile_schema)
    await device_profile.new(db=db, profile_name="High Density", airflow="Rear to front", height=1)
    await device_profile.save(db=db)

    # Create device template with profile
    device_template = await Node.init(db=db, schema=device_template_schema)
    await device_template.new(db=db, template_name="Juniper MX204", manufacturer="Juniper", model="MX204")
    await device_template.profiles.update(db=db, data=[device_profile])
    await device_template.save(db=db)

    applier = NodeProfilesApplier(
        db=db, branch=default_branch, profile_data_reader=ProfileDataReader(db=db, branch=default_branch)
    )
    await applier.apply_profiles(node=device_template)
    await device_template.save(db=db)

    # Verify device profile application
    assert device_template.airflow.value == "Rear to front"
    assert device_template.airflow.source_id == device_profile.id
    assert device_template.height.value == 1

    # Create interface templates with profile (loop for efficiency)
    interface_names = ["eth0", "eth1"]
    for name in interface_names:
        iface_template = await Node.init(db=db, schema=interface_template_schema)
        await iface_template.new(db=db, template_name=name, name=name, enabled=True, device=device_template)
        await iface_template.profiles.update(db=db, data=[interface_profile])
        await iface_template.save(db=db)
        await applier.apply_profiles(node=iface_template)
        await iface_template.save(db=db)

        # Verify profile application
        assert iface_template.speed.value == 10000
        assert iface_template.speed.source_id == interface_profile.id
        assert iface_template.mtu.value == 9000

    # Verify component relationships
    device_template = await NodeManager.get_one(id=device_template.id, db=db)
    device_interfaces = await device_template.interfaces.get_peers(db=db)
    assert len(device_interfaces) == 2

    # Verify all interfaces are templates with correct profile values
    for iface in device_interfaces.values():
        assert iface.get_kind().startswith("Template")
        assert iface.speed.value == 10000
        assert iface.mtu.value == 9000


# --------------------------------------------------------------------------
# Update
# --------------------------------------------------------------------------


async def test_node_update_local_attrs(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    obj1 = await Node.init(db=db, schema=criticality_schema)
    await obj1.new(db=db, name="low", level=4)
    await obj1.save(db=db)

    obj2 = await NodeManager.get_one(db=db, id=obj1.id)

    assert obj2.name.is_default is False
    assert obj2.level.is_default is False
    assert obj2.is_true.is_default is True
    assert obj2.is_false.is_default is True
    assert obj2.mylist.is_default is True

    obj2.name.value = "high"
    obj2.level.value = 1
    obj2.is_true.value = False
    obj2.is_false.value = True
    obj2.mylist.value = ["one", "two", "tree"]
    await obj2.save(db=db)

    nbr_rels = await count_relationships(db=db)

    obj3 = await NodeManager.get_one(db=db, id=obj1.id)
    assert obj3.name.value == "high"
    assert obj3.level.value == 1
    assert obj3.is_true.value is False
    assert obj3.is_false.value is True
    assert obj3.mylist.value == ["one", "two", "tree"]

    assert obj3.name.is_default is False
    assert obj3.level.is_default is False
    assert obj3.is_true.is_default is False
    assert obj3.is_false.is_default is False
    assert obj3.mylist.is_default is False

    # Validate that saving the object a second time doesn't do anything
    await obj2.save(db=db)
    assert await count_relationships(db=db) == nbr_rels


async def test_node_update_local_attrs_with_flags(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    fields_to_query = {"name": True, "level": True}
    obj1 = await Node.init(db=db, schema=criticality_schema)
    await obj1.new(db=db, name="low", level=4)
    await obj1.save(db=db)

    obj2 = await NodeManager.get_one(id=obj1.id, fields=fields_to_query, db=db)
    obj2.name.is_protected = True
    await obj2.save(db=db)

    obj3 = await NodeManager.get_one(id=obj1.id, fields=fields_to_query, db=db)
    assert obj3.name.is_protected is True


async def test_node_update_local_attrs_with_metadata(
    db: InfrahubDatabase, criticality_schema: NodeSchema, first_account: Node, second_account: Node, branch: Branch
) -> None:
    obj1 = await Node.init(db=db, branch=branch, schema=criticality_schema)
    await obj1.new(db=db, name="low", level=4)
    obj1.name.source = first_account
    await obj1.save(db=db)

    obj2 = await NodeManager.get_one(id=obj1.id, include_metadata=MetadataOptions.SOURCE, db=db, branch=branch)
    assert obj2.name.value == "low"
    assert obj2.name.source_id == first_account.id
    assert obj2.name.owner_id is None
    assert obj2.name.is_protected is False
    # make sure that source can be set when not included in get request
    obj2 = await NodeManager.get_one(id=obj1.id, db=db, branch=branch)
    assert obj2.name.value == "low"
    assert obj2.name.source_id is None
    assert obj2.name.owner_id is None
    assert obj2.name.is_protected is False
    obj2.name.source = second_account
    obj2.name.owner = first_account
    obj2.name.is_protected = True
    await obj2.save(db=db)

    obj3 = await NodeManager.get_one(id=obj1.id, include_metadata=MetadataOptions.LINKED_NODES, db=db, branch=branch)
    assert obj3.name.value == "low"
    assert obj3.name.source_id == second_account.id
    assert obj3.name.owner_id == first_account.id
    assert obj3.name.is_protected is True
    # make sure that source can be cleared when not included in get request
    obj3 = await NodeManager.get_one(id=obj1.id, db=db, branch=branch)
    assert obj3.name.value == "low"
    assert obj3.name.source_id is None
    obj3.name.clear_source()
    await obj3.save(db=db)

    obj4 = await NodeManager.get_one(id=obj1.id, include_metadata=MetadataOptions.LINKED_NODES, db=db, branch=branch)
    assert obj4.name.value == "low"
    assert obj4.name.source_id is None
    assert obj4.name.owner_id == first_account.id
    assert obj4.name.is_protected is True


@pytest.mark.parametrize("use_branch", [True, False])
async def test_update_related_node(
    db: InfrahubDatabase, data_schema: None, default_branch: Branch, use_branch: bool
) -> None:
    """This test has been written to troubleshoot a specific issue.

    where a relationship between 2 nodes was being deleted when one of the node was getting updated.

    """
    # ----------------------------------------------------------------
    # Define specific schema
    # ----------------------------------------------------------------
    SCHEMA = {
        "nodes": [
            {
                "name": "Tag",
                "namespace": "Testing",
                "default_filter": "name__value",
                "branch": BranchSupportType.AWARE.value,
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                    {"name": "description", "kind": "Text", "optional": True},
                ],
                "relationships": [
                    {"name": "person", "peer": "TestPerson", "cardinality": "one"},
                ],
            },
            {
                "name": "Person",
                "namespace": "Test",
                "default_filter": "firstname__value",
                "branch": BranchSupportType.AWARE.value,
                "attributes": [
                    {"name": "firstname", "kind": "Text"},
                    {"name": "lastname", "kind": "Text"},
                ],
                "relationships": [
                    {"name": "tags", "peer": "TestingTag", "cardinality": "many"},
                ],
            },
        ]
    }

    schema = SchemaRoot(**SCHEMA)
    registry.schema.register_schema(schema=schema, branch=default_branch.name)

    # ----------------------------------------------------------------
    # Create objects
    # ----------------------------------------------------------------
    p1 = await Node.init(db=db, schema="TestPerson")
    await p1.new(db=db, firstname="John", lastname="Doe")
    await p1.save(db=db)

    t1 = await Node.init(db=db, schema="TestingTag")
    await t1.new(db=db, name="Blue", description="The Blue tag", person=p1)
    await t1.save(db=db)
    t2 = await Node.init(db=db, schema="TestingTag")
    await t2.new(db=db, name="Red", description="The Red tag", person=p1)
    await t2.save(db=db)
    t3 = await Node.init(db=db, schema="TestingTag")
    await t3.new(db=db, name="Black", description="The Black tag", person=p1)
    await t3.save(db=db)
    t4 = await Node.init(db=db, schema="TestingTag")
    await t4.new(db=db, name="Blurple", description="The Blurple tag")
    await t4.save(db=db)

    if use_branch:
        branch = await create_branch(branch_name="branch1", db=db)
    else:
        branch = default_branch

    # ----------------------------------------------------------------
    # Query all tags attached to person
    # ----------------------------------------------------------------
    p11 = await NodeManager.get_one(db=db, branch=branch, id=p1.id)
    tags = await p11.tags.get(db=db)
    assert len(tags) == 3

    # ----------------------------------------------------------------
    # Update the description of Tag1 in the main branch
    # ----------------------------------------------------------------
    new_description = "New description in main"
    t11 = await NodeManager.get_one(db=db, branch=branch, id=t1.id)
    t11.description.value = new_description
    await t11.save(db=db)

    # ----------------------------------------------------------------
    # Re-query the tag via the related objects to validate that everything is still connected
    # ----------------------------------------------------------------
    p12 = await NodeManager.get_one(db=db, branch=branch, id=p1.id)
    tags = await p12.tags.get(db=db)
    assert len(tags) == 3

    # ----------------------------------------------------------------
    # Update the properties and flags of one of the tag relationships
    # ----------------------------------------------------------------
    p13 = await NodeManager.get_one(db=db, branch=branch, id=p1.id)
    tag_rels = await p13.tags.get_relationships(db=db)
    t1_tag_rel = [tag_rel for tag_rel in tag_rels if tag_rel.peer_id == t1.id]
    assert len(t1_tag_rel) == 1
    t1_tag_rel[0].source = t2
    t1_tag_rel[0].owner = t3
    t1_tag_rel[0].is_protected = True
    await p13.save(db=db)
    p14 = await NodeManager.get_one(db=db, branch=branch, id=p1.id)
    tag_rels = await p14.tags.get_relationships(db=db)
    t1_tag_rel = [tag_rel for tag_rel in tag_rels if tag_rel.peer_id == t1.id]
    assert len(t1_tag_rel) == 1
    t1_source = await t1_tag_rel[0].get_source(db=db)
    assert t1_source.get_id() == t2.id
    t1_owner = await t1_tag_rel[0].get_owner(db=db)
    assert t1_owner.get_id() == t3.id
    assert t1_tag_rel[0].is_protected is True

    # ----------------------------------------------------------------
    # Update and clear the properties and flags
    # ----------------------------------------------------------------
    t1_tag_rel[0].source = t3
    t1_tag_rel[0].clear_owner()
    await p14.save(db=db)
    p15 = await NodeManager.get_one(db=db, branch=branch, id=p1.id)
    tag_rels = await p15.tags.get_relationships(db=db)
    t1_tag_rel = [tag_rel for tag_rel in tag_rels if tag_rel.peer_id == t1.id]
    assert len(t1_tag_rel) == 1
    t1_source = await t1_tag_rel[0].get_source(db=db)
    assert t1_source.get_id() == t3.id
    t1_owner = await t1_tag_rel[0].get_owner(db=db)
    assert t1_owner is None
    assert t1_tag_rel[0].is_protected is True

    # ----------------------------------------------------------------
    # clear the source node
    # ----------------------------------------------------------------
    t1_tag_rel[0].clear_source()
    await p15.save(db=db)
    p16 = await NodeManager.get_one(db=db, branch=branch, id=p1.id)
    tag_rels = await p16.tags.get_relationships(db=db)
    t1_tag_rel = [tag_rel for tag_rel in tag_rels if tag_rel.peer_id == t1.id]
    assert len(t1_tag_rel) == 1
    t1_source = await t1_tag_rel[0].get_source(db=db)
    assert t1_source is None
    t1_owner = await t1_tag_rel[0].get_owner(db=db)
    assert t1_owner is None
    assert t1_tag_rel[0].is_protected is True


# --------------------------------------------------------------------------
# Delete
# --------------------------------------------------------------------------


async def test_node_delete_local_attrs(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    obj2 = await Node.init(db=db, schema=criticality_schema)
    await obj2.new(db=db, name="medium", level=3, description="My desc", color="#333333")
    await obj2.save(db=db)

    obj1 = await Node.init(db=db, schema=criticality_schema)
    await obj1.new(db=db, name="low", level=4)
    await obj1.save(db=db)

    time1 = Timestamp()

    obj22 = await NodeManager.get_one(id=obj2.id, at=time1, db=db)
    assert obj22

    await obj22.delete(db=db)

    assert await NodeManager.get_one(id=obj1.id, db=db)
    assert not await NodeManager.get_one(id=obj2.id, db=db)


async def test_node_delete_query_past(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    obj1 = await Node.init(db=db, schema=criticality_schema)
    await obj1.new(db=db, name="low", level=4)
    await obj1.save(db=db)

    obj2 = await Node.init(db=db, schema=criticality_schema)
    await obj2.new(db=db, name="medium", level=3, description="My desc", color="#333333")
    await obj2.save(db=db)

    time1 = Timestamp()

    obj22 = await NodeManager.get_one(id=obj2.id, db=db)
    assert obj22

    await obj22.delete(db=db)

    assert await NodeManager.get_one(id=obj1.id, db=db)
    assert not await NodeManager.get_one(id=obj2.id, db=db)
    assert await NodeManager.get_one(id=obj2.id, at=time1, db=db)


async def test_node_delete_local_attrs_in_branch(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    obj1 = await Node.init(db=db, schema=criticality_schema)
    await obj1.new(db=db, name="low", level=4)
    await obj1.save(db=db)

    obj2 = await Node.init(db=db, schema=criticality_schema)
    await obj2.new(db=db, name="medium", level=3, description="My desc", color="#333333")
    await obj2.save(db=db)

    branch1 = Branch(name="branch1", status="OPEN")
    await branch1.save(db=db)

    obj21 = await NodeManager.get_one(id=obj2.id, branch=branch1, db=db)
    assert obj21

    await obj21.delete(db=db)

    assert await NodeManager.get_one(id=obj1.id, db=db)
    assert await NodeManager.get_one(id=obj2.id, db=db)
    assert not await NodeManager.get_one(id=obj2.id, branch=branch1, db=db)

    resp = await NodeManager.query(db=db, schema=criticality_schema)
    assert len(resp) == 2

    resp = await NodeManager.query(db=db, schema=criticality_schema, branch=branch1)
    assert len(resp) == 1


async def test_node_delete_with_relationship_bidir(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    p1 = await Node.init(db=db, schema="TestPerson")
    await p1.new(db=db, name="John", height=180)
    await p1.save(db=db)

    c1 = await Node.init(db=db, schema="TestCar")
    await c1.new(db=db, name="volt", nbr_seats=4, is_electric=True, owner=p1)
    await c1.save(db=db)

    c2 = await Node.init(db=db, schema="TestCar")
    await c2.new(db=db, name="accord", nbr_seats=5, is_electric=False, owner=p1.id)
    await c2.save(db=db)

    time1 = Timestamp()

    await c1.delete(db=db)

    resp = await NodeManager.query(schema="TestCar", db=db)
    assert len(resp) == 1
    resp = await NodeManager.query(schema="TestCar", at=time1, db=db)
    assert len(resp) == 2

    p11 = await NodeManager.get_one(id=p1.id, db=db)
    assert len(list(await p11.cars.get(db=db))) == 1

    p12 = await NodeManager.get_one(id=p1.id, at=time1, db=db)
    assert len(list(await p12.cars.get(db=db))) == 2


# --------------------------------------------------------------------------
# With Branch
# --------------------------------------------------------------------------


async def test_node_create_in_branch(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    branch1 = await create_branch(branch_name="branch1", db=db)

    obj = await Node.init(db=db, schema=criticality_schema, branch=branch1)
    await obj.new(db=db, name="low", level=4)
    await obj.save(db=db)

    assert await NodeManager.get_one(id=obj.id, branch=default_branch, db=db) is None
    obj2 = await NodeManager.get_one(id=obj.id, branch=branch1, db=db)
    assert obj2.id == obj.id


async def test_node_update_in_branch(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    obj1 = await Node.init(db=db, schema=criticality_schema)
    await obj1.new(db=db, name="low", level=4)
    await obj1.save(db=db)

    branch1 = await create_branch(branch_name="branch1", db=db)

    obj2 = await NodeManager.get_one(id=obj1.id, branch=branch1, db=db)
    obj2.name.value = "High"
    obj2.level.value = 5
    await obj2.save(db=db)

    obj11 = await NodeManager.get_one(id=obj1.id, db=db)
    assert obj11.name.value == "low"
    assert obj11.level.value == 4

    obj21 = await NodeManager.get_one(id=obj1.id, branch=branch1, db=db)
    assert obj21.name.value == "High"
    assert obj21.level.value == 5


# --------------------------------------------------------------------------
# With Global Branch
# --------------------------------------------------------------------------


async def test_node_create_in_branch_global(
    db: InfrahubDatabase, default_branch: Branch, fruit_tag_schema_global: SchemaRoot
) -> None:
    branch1 = await create_branch(branch_name="branch1", db=db)

    obj = await Node.init(db=db, schema="GardenFruit", branch=branch1)
    await obj.new(db=db, name="apple")
    await obj.save(db=db)

    obj21 = await NodeManager.get_one(id=obj.id, branch=default_branch, db=db)
    assert obj21.id == obj.id

    obj22 = await NodeManager.get_one(id=obj.id, branch=branch1, db=db)
    assert obj22.id == obj.id


async def test_node_update_in_branch_global(
    db: InfrahubDatabase, default_branch: Branch, fruit_tag_schema_global: SchemaRoot
) -> None:
    obj1 = await Node.init(db=db, schema="GardenFruit")
    await obj1.new(db=db, name="RedApple")
    await obj1.save(db=db)

    branch1 = await create_branch(branch_name="branch1", db=db)

    obj2 = await NodeManager.get_one(id=obj1.id, branch=branch1, db=db)
    obj2.name.value = "Green Apple"
    obj2.description.value = "A Green Apple"
    await obj2.save(db=db)

    obj11 = await NodeManager.get_one(id=obj1.id, db=db)
    assert obj11.name.value == "Green Apple"
    assert obj11.description.value == "A Green Apple"

    obj21 = await NodeManager.get_one(id=obj1.id, branch=branch1, db=db)
    assert obj21.name.value == "Green Apple"
    assert obj21.description.value == "A Green Apple"


async def test_node_update_attribute_hybrid_in_branch_global(
    db: InfrahubDatabase, default_branch: Branch, fruit_tag_schema_global: SchemaRoot
) -> None:
    red = await Node.init(db=db, schema="TestingTag")
    await red.new(db=db, name="red")
    await red.save(db=db)

    f1 = await Node.init(db=db, schema="GardenFruit")
    await f1.new(db=db, name="apple", tags=[red])
    await f1.save(db=db)

    f2 = await Node.init(db=db, schema="GardenFruit")
    await f2.new(db=db, name="pineapple")
    await f2.save(db=db)

    branch1 = await create_branch(branch_name="branch1", db=db)

    blue = await Node.init(db=db, schema="TestingTag", branch=branch1)
    await blue.new(db=db, name="blue")
    await blue.save(db=db)

    # Update attribute that don't have the same branch awareness as their parent node
    red_branch = await NodeManager.get_one(id=red.id, branch=branch1, db=db)
    red_branch.color.value = "#555555"
    await red_branch.save(db=db)

    f2_main = await NodeManager.get_one(id=f1.id, db=db)
    f2_main.branch_aware_attr.value = "New value in main after the creation of the branch"
    await f2_main.save(db=db)

    f2_branch = await NodeManager.get_one(id=f2.id, branch=branch1, db=db)
    assert f2_branch.branch_aware_attr.value is None

    red_main = await NodeManager.get_one(id=red.id, db=db)
    assert red_main.color.value == "#555555"


async def test_node_relationship_in_branch_global(
    db: InfrahubDatabase, default_branch: Branch, fruit_tag_schema_global: SchemaRoot
) -> None:
    red = await Node.init(db=db, schema="TestingTag")
    await red.new(db=db, name="red")
    await red.save(db=db)

    f1 = await Node.init(db=db, schema="GardenFruit")
    await f1.new(db=db, name="apple", tags=[red])
    await f1.save(db=db)

    f2 = await Node.init(db=db, schema="GardenFruit")
    await f2.new(db=db, name="pineapple")
    await f2.save(db=db)

    branch1 = await create_branch(branch_name="branch1", db=db)

    blue = await Node.init(db=db, schema="TestingTag", branch=branch1)
    await blue.new(db=db, name="blue")
    await blue.save(db=db)

    # Add relationships to F2 in the branch
    f2_branch = await NodeManager.get_one(id=f2.id, branch=branch1, db=db)
    await f2_branch.tags.update(db=db, data=[red, blue])
    await f2_branch.related_fruits.update(db=db, data=[f1])
    await f2_branch.save(db=db)

    # Validate that the new relationships are visible from the other node only in the branch
    # Because BuiltinTag is branch aware
    red_main = await NodeManager.get_one(id=red.id, db=db)
    rels = await red_main.related_fruits.get(db=db)
    assert len(rels) == 1

    red_branch = await NodeManager.get_one(id=red.id, branch=branch1, db=db)
    rels = await red_branch.related_fruits.get(db=db)
    assert len(rels) == 2

    # Validate that the new relationships are:
    # - visible from the only in the branch for BuiltinTag
    # - Visible on all branches for GardenFruit
    f2_main = await NodeManager.get_one(id=f2.id, db=db)
    assert len(await f2_main.tags.get(db=db)) == 0
    assert len(await f2_main.related_fruits.get(db=db)) == 1

    f2_branch = await NodeManager.get_one(id=f2.id, branch=branch1, db=db)
    await f2_branch.related_fruits.update(db=db, data=[])
    await f2_branch.save(db=db)

    f2_main = await NodeManager.get_one(id=f2.id, db=db)
    assert len(await f2_main.related_fruits.get(db=db)) == 0


async def test_node_delete_in_branch_global(
    db: InfrahubDatabase, default_branch: Branch, fruit_tag_schema_global: SchemaRoot
) -> None:
    red = await Node.init(db=db, schema="TestingTag")
    await red.new(db=db, name="red")
    await red.save(db=db)

    f1 = await Node.init(db=db, schema="GardenFruit")
    await f1.new(db=db, name="apple", tags=[red])
    await f1.save(db=db)

    f2 = await Node.init(db=db, schema="GardenFruit")
    await f2.new(db=db, name="pineapple", tags=[red])
    await f2.save(db=db)

    branch1 = await create_branch(branch_name="branch1", db=db)

    f1_branch = await NodeManager.get_one(id=f1.id, branch=branch1, db=db)
    await f1_branch.delete(db=db)

    resp = await NodeManager.query(db=db, schema="GardenFruit")
    assert len(resp) == 1

    resp = await NodeManager.query(db=db, schema="GardenFruit", branch=branch1)
    assert len(resp) == 1

    red_main = await NodeManager.get_one(id=red.id, branch=branch1, db=db)
    assert len(await red_main.related_fruits.get(db=db)) == 1

    red_branch = await NodeManager.get_one(id=red.id, branch=branch1, db=db)
    assert len(await red_branch.related_fruits.get(db=db)) == 1


# --------------------------------------------------------------------------
# With Interface
# --------------------------------------------------------------------------


async def test_node_relationship_interface(
    db: InfrahubDatabase, default_branch: Branch, vehicule_person_schema: None
) -> None:
    d1 = await Node.init(db=db, schema="TestCar")
    await d1.new(db=db, name="Porsche 911", nbr_doors=2)
    await d1.save(db=db)

    b1 = await Node.init(db=db, schema="TestBoat")
    await b1.new(db=db, name="Laser", has_sails=True)
    await b1.save(db=db)

    p1 = await Node.init(db=db, schema="TestPerson")
    await p1.new(db=db, name="John Doe", vehicules=[d1, b1])
    await p1.save(db=db)

    obj1 = await NodeManager.get_one(id=p1.id, branch=default_branch, db=db)
    vehicules = await obj1.vehicules.get(db=db)
    assert len(vehicules) == 2


# --------------------------------------------------------------------------
# Serialize
# --------------------------------------------------------------------------


async def test_node_serialize_prefix(db: InfrahubDatabase, default_branch: Branch, prefix_schema: SchemaRoot) -> None:
    prefix = registry.schema.get(name="TestPrefix")

    p1 = await Node.init(db=db, schema=prefix)
    await p1.new(db=db, prefix="192.0.2.1", name="prefix1")
    await p1.save(db=db)

    retrieve_p1 = await NodeManager.get_one(id=p1.id, db=db)
    assert retrieve_p1.prefix.value == "192.0.2.1/32"

    p2 = await Node.init(db=db, schema=prefix)
    await p2.new(db=db, prefix="192.0.2.1/255.255.255.255", name="prefix2")
    await p2.save(db=db)

    retrieve_p2 = await NodeManager.get_one(id=p1.id, db=db)
    assert retrieve_p2.prefix.value == "192.0.2.1/32"

    p3 = await Node.init(db=db, schema=prefix)
    await p3.new(db=db, prefix="2001:db8::/128", name="prefix3")
    await p3.save(db=db)

    retrieve_p3 = await NodeManager.get_one(id=p3.id, db=db)
    assert retrieve_p3.prefix.value == "2001:db8::/128"


async def test_node_serialize_address(db: InfrahubDatabase, default_branch: Branch, prefix_schema: SchemaRoot) -> None:
    ip = registry.schema.get(name="TestIp")

    i1 = await Node.init(db=db, schema=ip)
    await i1.new(db=db, address="192.0.2.1", name="ip1")
    await i1.save(db=db)

    retrieve_i1 = await NodeManager.get_one(id=i1.id, db=db)
    assert retrieve_i1.address.value == "192.0.2.1/32"

    i2 = await Node.init(db=db, schema=ip)
    await i2.new(db=db, address="2001:db8::", name="ip2")
    await i2.save(db=db)

    retrieve_i2 = await NodeManager.get_one(id=i2.id, db=db)
    assert retrieve_i2.address.value == "2001:db8::/128"


async def test_update_reports_the_parent_only_when_something_changed(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    person = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await person.new(db=db, name="John", height=180)
    await person.save(db=db)

    car = await Node.init(db=db, schema="TestCar", branch=default_branch)
    await car.new(db=db, name="accord", nbr_seats=5, owner=person.id)
    await car.save(db=db)

    loaded = await NodeManager.get_one(db=db, id=car.id, branch=default_branch, raise_on_error=True)
    counting_db = CountingInfrahubDatabase.from_db(db=db)

    loaded.nbr_seats.value = 5
    await loaded.save(db=counting_db, fields=["nbr_seats"])

    assert loaded.node_changelog.has_changes is False
    assert loaded.node_changelog.parent is None
    assert counting_db.count_for(RelationshipGetPeerQuery.name) == 0

    counting_db.reset_counts()
    loaded.nbr_seats.value = 4
    await loaded.save(db=counting_db, fields=["nbr_seats"])

    assert loaded.node_changelog.has_changes is True
    assert loaded.node_changelog.parent is not None
    assert loaded.node_changelog.parent.node_id == person.id
    assert loaded.node_changelog.parent.node_kind == "TestPerson"
    assert counting_db.count_for(RelationshipGetPeerQuery.name) == 1

    reloaded = await NodeManager.get_one(db=db, id=car.id, branch=default_branch, raise_on_error=True)
    assert reloaded.nbr_seats.value == 4


async def test_update_reads_only_the_added_peers_of_cardinality_many(
    db: InfrahubDatabase,
    default_branch: Branch,
    person_jack_tags_main: Node,
    tag_blue_main: Node,
    tag_red_main: Node,
    tag_black_main: Node,
) -> None:
    person = await NodeManager.get_one(db=db, id=person_jack_tags_main.id, branch=default_branch, raise_on_error=True)
    counting_db = CountingInfrahubDatabase.from_db(db=db)

    tags = person.get_relationship(name="tags")
    await tags.update(db=db, data=[{"id": tag_blue_main.id}, {"id": tag_red_main.id}])
    await person.read_peers_not_in_hand(db=counting_db, relationship_names=["tags"])

    assert counting_db.count_for(NodeListGetInfoQuery.name) == 0

    await tags.update(db=db, data=[{"id": tag_blue_main.id}, {"id": tag_red_main.id}, {"id": tag_black_main.id}])
    await person.read_peers_not_in_hand(db=counting_db, relationship_names=["tags"])

    assert counting_db.count_for(NodeListGetInfoQuery.name) == 1
    assert counting_db.rows_for(NodeListGetInfoQuery.name) == 1
    # Neither the name nor the description of the tag is read.
    assert counting_db.rows_for(NodeListGetAttributeQuery.name) <= 1

    await person.save(db=db, fields=["tags"])

    changelog = person.node_changelog.relationships["tags"]
    assert [(peer.peer_id, peer.peer_kind) for peer in changelog.peer_entries()] == [
        (tag_black_main.id, InfrahubKind.TAG)
    ]
    reloaded = await NodeManager.get_one(db=db, id=person.id, branch=default_branch, raise_on_error=True)
    assert set(await reloaded.get_relationship(name="tags").get_peers(db=db)) == {
        tag_blue_main.id,
        tag_red_main.id,
        tag_black_main.id,
    }
