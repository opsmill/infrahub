from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.convert_object_type import ConversionFieldInput, ConversionFieldValue

from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.core.ownership.models import (
    NODE_HOLDER,
    NODE_SOURCES_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
    OwnerOrigin,
    OwnerState,
    ResolvedOwnership,
    StoredOwnerState,
)
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.ownership.resolver import OwnershipResolver
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.graphql.mutations import convert_object_type as convert_object_type_mutation
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from tests.helpers.graphql import graphql
from tests.helpers.ownership import live_owners

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


async def test_convert_object_type_with_profile_error(
    db: InfrahubDatabase, schemas_conversion: dict[str, Any], default_branch: Branch
) -> None:
    """Test that converting an object type with a profile returns the appropriate error message."""
    schema = SchemaRoot(**schemas_conversion)
    registry.schema.register_schema(schema=schema, branch=default_branch.name)

    person1_profile = await Node.init(db=db, schema="ProfileTestconvPerson1")
    await person1_profile.new(db=db, profile_name="person1-profile", profile_priority=10, height=175)
    await person1_profile.save(db=db)

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    create_person_mutation = f"""
    mutation {{
        TestconvPerson1Create(data: {{
            name: {{value: "John"}},
            profiles: {{peers: [{{id: "{person1_profile.id}"}}]}}
        }}) {{
            ok
            object {{
                id
            }}
        }}
    }}
    """

    create_result = await graphql(
        schema=gql_params.schema,
        source=create_person_mutation,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert create_result.errors is None
    assert create_result.data
    assert create_result.data["TestconvPerson1Create"]["ok"] is True
    person1_node_id = create_result.data["TestconvPerson1Create"]["object"]["id"]

    mapping = {
        "name": ConversionFieldInput(source_field="name"),
        "age": ConversionFieldInput(data=ConversionFieldValue(attribute_value=30)),
    }
    mapping_dict = {field_name: model.model_dump(mode="json") for field_name, model in mapping.items()}

    result = await graphql(
        schema=gql_params.schema,
        source=CONVERT_OBJECT_TYPE_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "node_id": person1_node_id,
            "target_kind": "TestconvPerson2",
            "fields_mapping": mapping_dict,
        },
    )

    assert result.errors
    assert (
        "The attribute 'height' is from a profile, converting objects that use profiles is not yet supported."
        in str(result.errors)
    )


async def test_convert_object_type_already_converted_returns_not_found(
    db: InfrahubDatabase, schemas_conversion: dict[str, Any], default_branch: Branch
) -> None:
    """Re-converting a node whose id was consumed by a prior conversion reports a not-found error."""
    schema = SchemaRoot(**schemas_conversion)
    registry.schema.register_schema(schema=schema, branch=default_branch.name)

    person1 = await Node.init(db=db, schema="TestconvPerson1")
    await person1.new(db=db, name="John")
    await person1.save(db=db)
    person1_node_id = person1.id

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    mapping = {
        "name": ConversionFieldInput(source_field="name"),
        "age": ConversionFieldInput(data=ConversionFieldValue(attribute_value=30)),
    }
    mapping_dict = {field_name: model.model_dump(mode="json") for field_name, model in mapping.items()}

    first_result = await graphql(
        schema=gql_params.schema,
        source=CONVERT_OBJECT_TYPE_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "node_id": person1_node_id,
            "target_kind": "TestconvPerson2",
            "fields_mapping": mapping_dict,
        },
    )

    assert first_result.errors is None
    assert first_result.data
    assert first_result.data["ConvertObjectType"]["ok"] is True

    second_result = await graphql(
        schema=gql_params.schema,
        source=CONVERT_OBJECT_TYPE_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "node_id": person1_node_id,
            "target_kind": "TestconvPerson2",
            "fields_mapping": mapping_dict,
        },
    )

    assert second_result.errors
    assert [error.message for error in second_result.errors] == [
        f"Unable to find the node {person1_node_id} / Node in the database."
    ]


async def _write_owners(
    db: InfrahubDatabase, branch: Branch, node_id: str, states: dict[HolderKey, StoredOwnerState]
) -> None:
    repository = OwnershipRepository(db=db, branch=branch, at=None)
    for holder, state in states.items():
        await repository.write(
            node_id=node_id, holder=holder, state=state, write_branch=branch, at=Timestamp(), user_id="test-user-id"
        )


async def _convert_person(db: InfrahubDatabase, branch: Branch, node_id: str, fields_mapping: dict[str, Any]) -> str:
    gql_params = await prepare_graphql_params(db=db, branch=branch)
    result = await graphql(
        schema=gql_params.schema,
        source=CONVERT_OBJECT_TYPE_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"node_id": node_id, "target_kind": "TestconvPerson2", "fields_mapping": fields_mapping},
    )
    assert result.errors is None
    assert result.data
    return result.data["ConvertObjectType"]["node"]["id"]


async def test_convert_object_type_keeps_node_owners_and_sources(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    schemas_conversion: dict[str, Any],
) -> None:
    registry.schema.register_schema(schema=SchemaRoot(**schemas_conversion), branch=default_branch.name)
    default_branch.update_schema_hash()
    group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
    await group.new(db=db, name="dc-emea")
    await group.save(db=db)
    new_ids: dict[str, str] = {}
    for name, owner_ids in {"with-owners": (group.id,), "without-owner": ()}.items():
        person = await Node.init(db=db, schema="TestconvPerson1")
        await person.new(db=db, name=name)
        await person.save(db=db)
        state = StoredOwnerState(owner_ids=owner_ids)
        await _write_owners(
            db=db, branch=default_branch, node_id=person.id, states={NODE_HOLDER: state, NODE_SOURCES_HOLDER: state}
        )

        new_ids[name] = await _convert_person(
            db=db,
            branch=default_branch,
            node_id=person.id,
            fields_mapping={"name": {"source_field": "name"}, "age": {"data": {"attribute_value": 30}}},
        )

    stored = await OwnershipRepository(db=db, branch=default_branch, at=None).read(node_ids=list(new_ids.values()))
    assert {
        name: (stored[node_id].get(NODE_HOLDER).owner_ids, stored[node_id].get(NODE_SOURCES_HOLDER).owner_ids)
        for name, node_id in new_ids.items()
    } == {"with-owners": ((group.id,), (group.id,)), "without-owner": ((), None)}


@pytest.mark.parametrize(
    "deleted",
    [pytest.param(("dc-emea",), id="one_owner_deleted"), pytest.param(("dc-emea", "dc-security"), id="all_deleted")],
)
async def test_convert_object_type_keeps_the_deleted_owners_of_the_node(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    schemas_conversion: dict[str, Any],
    deleted: tuple[str, ...],
) -> None:
    registry.schema.register_schema(schema=SchemaRoot(**schemas_conversion), branch=default_branch.name)
    default_branch.update_schema_hash()
    groups: dict[str, Node] = {}
    for name in ("dc-emea", "dc-security"):
        groups[name] = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
        await groups[name].new(db=db, name=name)
        await groups[name].save(db=db)
    owner_ids = tuple(sorted(group.id for group in groups.values()))
    person = await Node.init(db=db, schema="TestconvPerson1")
    await person.new(db=db, name="deleted-owners")
    await person.save(db=db)
    await _write_owners(
        db=db, branch=default_branch, node_id=person.id, states={NODE_HOLDER: StoredOwnerState(owner_ids=owner_ids)}
    )
    for name in deleted:
        await groups[name].delete(db=db)

    new_id = await _convert_person(
        db=db,
        branch=default_branch,
        node_id=person.id,
        fields_mapping={"name": {"source_field": "name"}, "age": {"data": {"attribute_value": 30}}},
    )

    stored = await OwnershipRepository(db=db, branch=default_branch, at=None).read(node_ids=[new_id])
    assert stored[new_id].get(NODE_HOLDER) == StoredOwnerState(owner_ids=owner_ids)


async def test_convert_object_type_of_a_node_whose_sources_hold_a_profile(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    schemas_conversion: dict[str, Any],
    session_admin: AccountSession,
) -> None:
    registry.schema.register_schema(schema=SchemaRoot(**schemas_conversion), branch=default_branch.name)
    default_branch.update_schema_hash()
    group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
    await group.new(db=db, name="dc-emea")
    await group.save(db=db)
    gql_params = await prepare_graphql_params(
        db=db,
        branch=default_branch,
        account_session=session_admin,
        service=await InfrahubServices.new(workflow=WorkflowLocalExecution()),
    )

    async def run_mutation(source: str, variables: dict[str, Any]) -> dict[str, Any]:
        result = await graphql(
            schema=gql_params.schema,
            source=source,
            context_value=gql_params.context,
            root_value=None,
            variable_values=variables,
        )
        assert result.errors is None
        assert result.data
        return result.data

    profile = await run_mutation(
        """
        mutation($group: String!) {
            ProfileTestconvPerson1Create(
                data: {profile_name: {value: "gives-sources"}, node_metadata: {target_sources: [{id: $group}]}}
            ) { object { id } }
        }
        """,
        {"group": group.id},
    )
    profile_id = profile["ProfileTestconvPerson1Create"]["object"]["id"]
    person = await run_mutation(
        """
        mutation($profile: String!) {
            TestconvPerson1Create(data: {name: {value: "Jane"}, profiles: {peers: [{id: $profile}]}}) { object { id } }
        }
        """,
        {"profile": profile_id},
    )
    person_id = person["TestconvPerson1Create"]["object"]["id"]
    stored = await OwnershipRepository(db=db, branch=default_branch, at=None).read(node_ids=[person_id])
    assert sorted(stored[person_id].get(NODE_SOURCES_HOLDER).owner_ids or ()) == sorted([group.id, profile_id])

    new_id = await _convert_person(
        db=db,
        branch=default_branch,
        node_id=person_id,
        fields_mapping={
            "name": {"source_field": "name"},
            "age": {"data": {"attribute_value": 30}},
            "profiles": {"data": {"peers_ids": []}},
        },
    )

    stored = await OwnershipRepository(db=db, branch=default_branch, at=None).read(node_ids=[new_id])
    assert sorted(stored[new_id].get(NODE_SOURCES_HOLDER).owner_ids or ()) == sorted([group.id, profile_id])


async def test_convert_object_type_gives_the_owners_of_a_template_copy_as_own_owners(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    schemas_conversion: dict[str, Any],
) -> None:
    nodes = [
        {**node, "generate_template": True} if node["name"] == "Person1" else node
        for node in schemas_conversion["nodes"]
    ]
    registry.schema.register_schema(
        schema=SchemaRoot(**{**schemas_conversion, "nodes": nodes}), branch=default_branch.name
    )
    default_branch.update_schema_hash()
    group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
    await group.new(db=db, name="dc-emea")
    await group.save(db=db)
    template = await Node.init(db=db, schema="TemplateTestconvPerson1")
    await template.new(db=db, template_name="person-template")
    await template.save(db=db)
    person = await Node.init(db=db, schema="TestconvPerson1")
    await person.new(db=db, name="template-copy")
    await person.save(db=db)
    name_holder = HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="name")
    copied = StoredOwnerState(owner_ids=(group.id,), template_id=template.id)
    await _write_owners(
        db=db, branch=default_branch, node_id=person.id, states={NODE_HOLDER: copied, name_holder: copied}
    )

    new_id = await _convert_person(
        db=db,
        branch=default_branch,
        node_id=person.id,
        fields_mapping={"name": {"source_field": "name"}, "age": {"data": {"attribute_value": 30}}},
    )

    repository = OwnershipRepository(db=db, branch=default_branch, at=None)
    stored = await repository.read(node_ids=[new_id], attributes=True)
    own = StoredOwnerState(owner_ids=(group.id,))
    assert dict(stored[new_id].holders) == {NODE_HOLDER: own, name_holder: own}
    assert await OwnershipResolver(repository=repository, liveness=True).resolve(node_ids=[new_id]) == {
        new_id: ResolvedOwnership(
            state=OwnerState.OWNERS,
            owners=live_owners(group.id),
            origin=OwnerOrigin.SELF,
            origin_node_id=new_id,
        )
    }


async def test_convert_object_type_gives_the_owners_that_the_node_holds_when_its_transaction_starts(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    schemas_conversion: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry.schema.register_schema(schema=SchemaRoot(**schemas_conversion), branch=default_branch.name)
    default_branch.update_schema_hash()
    group_ids = []
    for name in ("dc-emea", "dc-security"):
        group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
        await group.new(db=db, name=name)
        await group.save(db=db)
        group_ids.append(group.id)
    person = await Node.init(db=db, schema="TestconvPerson1")
    await person.new(db=db, name="owners-changed")
    await person.save(db=db)
    await _write_owners(
        db=db,
        branch=default_branch,
        node_id=person.id,
        states={NODE_HOLDER: StoredOwnerState(owner_ids=(group_ids[0],))},
    )
    convert = convert_object_type_mutation.convert_and_validate_object_type

    async def convert_after_another_write(**kwargs: Any) -> Node:
        # Another request changes the owners after the mutation read the node.
        await _write_owners(
            db=db,
            branch=default_branch,
            node_id=person.id,
            states={NODE_HOLDER: StoredOwnerState(owner_ids=(group_ids[1],))},
        )
        return await convert(**kwargs)

    monkeypatch.setattr(convert_object_type_mutation, "convert_and_validate_object_type", convert_after_another_write)

    new_id = await _convert_person(
        db=db,
        branch=default_branch,
        node_id=person.id,
        fields_mapping={"name": {"source_field": "name"}, "age": {"data": {"attribute_value": 30}}},
    )

    stored = await OwnershipRepository(db=db, branch=default_branch, at=None).read(node_ids=[new_id])
    assert stored[new_id].get(NODE_HOLDER).owner_ids == (group_ids[1],)


async def test_convert_object_type_keeps_the_owners_of_mapped_attributes(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    schemas_conversion: dict[str, Any],
) -> None:
    registry.schema.register_schema(schema=SchemaRoot(**schemas_conversion), branch=default_branch.name)
    default_branch.update_schema_hash()
    group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
    await group.new(db=db, name="dc-emea")
    await group.save(db=db)
    person = await Node.init(db=db, schema="TestconvPerson1")
    await person.new(db=db, name="with-attribute-owners", height=180, favorite_color="red")
    await person.save(db=db)
    owned = StoredOwnerState(owner_ids=(group.id,))
    await _write_owners(
        db=db,
        branch=default_branch,
        node_id=person.id,
        states={
            HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="name"): owned,
            HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="height"): StoredOwnerState(owner_ids=()),
            HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="favorite_color"): owned,
        },
    )

    new_id = await _convert_person(
        db=db,
        branch=default_branch,
        node_id=person.id,
        fields_mapping={
            "name": {"source_field": "name"},
            "age": {"data": {"attribute_value": 30}},
            "favorite_color": {"data": {"attribute_value": "green"}},
        },
    )

    stored = await OwnershipRepository(db=db, branch=default_branch, at=None).read(node_ids=[new_id], attributes=True)
    assert {
        holder.attribute: state.owner_ids
        for holder, state in stored[new_id].holders.items()
        if holder.is_attribute and holder.holds is HolderList.OWNERS
    } == {"name": (group.id,), "height": ()}


@pytest.mark.parametrize("on_a_branch", [False, True], ids=["default-branch", "branch"])
async def test_convert_object_type_gives_the_sources_of_an_attribute_to_the_attribute_mapped_from_it(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    schemas_conversion: dict[str, Any],
    on_a_branch: bool,
) -> None:
    registry.schema.register_schema(schema=SchemaRoot(**schemas_conversion), branch=default_branch.name)
    default_branch.update_schema_hash()
    group_ids: list[str] = []
    for name in ("dc-emea", "network-emea"):
        group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
        await group.new(db=db, name=name)
        await group.save(db=db)
        group_ids.append(group.id)
    person = await Node.init(db=db, schema="TestconvPerson1")
    await person.new(db=db, name="with-attribute-sources", height=180, favorite_color="red")
    await person.save(db=db)
    color_sources = HolderKey(vertex=HolderVertex.ATTRIBUTE, holds=HolderList.SOURCES, attribute="favorite_color")
    height_sources = HolderKey(vertex=HolderVertex.ATTRIBUTE, holds=HolderList.SOURCES, attribute="height")
    await _write_owners(
        db=db,
        branch=default_branch,
        node_id=person.id,
        states={
            color_sources: StoredOwnerState(owner_ids=tuple(group_ids)),
            height_sources: StoredOwnerState(owner_ids=(group_ids[0],)),
        },
    )
    branch = await create_branch(db=db, branch_name="conversion") if on_a_branch else default_branch

    new_id = await _convert_person(
        db=db,
        branch=branch,
        node_id=person.id,
        fields_mapping={
            "age": {"data": {"attribute_value": 30}},
            "citizenship": {"source_field": "favorite_color"},
            "favorite_color": {"data": {"attribute_value": "green"}},
            "height": {"data": {"attribute_value": 170}},
        },
    )

    stored = await OwnershipRepository(db=db, branch=branch, at=None).read(node_ids=[new_id], attributes=True)
    assert {
        holder.attribute: set(state.owner_ids or ())
        for holder, state in stored[new_id].holders.items()
        if holder.holds == HolderList.SOURCES and holder.attribute is not None
    } == {"citizenship": set(group_ids)}
    if on_a_branch:
        on_default_branch = await OwnershipRepository(db=db, branch=default_branch, at=None).read(
            node_ids=[person.id], attributes=True
        )
        assert set(on_default_branch[person.id].get(color_sources).owner_ids or ()) == set(group_ids)


async def test_convert_object_type_on_a_branch_keeps_the_owners_of_the_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    schemas_conversion: dict[str, Any],
) -> None:
    registry.schema.register_schema(schema=SchemaRoot(**schemas_conversion), branch=default_branch.name)
    default_branch.update_schema_hash()
    group_ids: dict[str, str] = {}
    for name in ("dc-emea", "network-emea"):
        group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
        await group.new(db=db, name=name)
        await group.save(db=db)
        group_ids[name] = group.id
    person = await Node.init(db=db, schema="TestconvPerson1")
    await person.new(db=db, name="branch-owners")
    await person.save(db=db)
    name_holder = HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="name")
    main_owners = StoredOwnerState(owner_ids=(group_ids["dc-emea"],))
    await _write_owners(
        db=db, branch=default_branch, node_id=person.id, states={NODE_HOLDER: main_owners, name_holder: main_owners}
    )
    branch = await create_branch(db=db, branch_name="conversion")
    branch_owners = StoredOwnerState(owner_ids=(group_ids["network-emea"],))
    await _write_owners(db=db, branch=branch, node_id=person.id, states={NODE_HOLDER: branch_owners})

    new_id = await _convert_person(
        db=db,
        branch=branch,
        node_id=person.id,
        fields_mapping={"name": {"source_field": "name"}, "age": {"data": {"attribute_value": 30}}},
    )

    on_branch = await OwnershipRepository(db=db, branch=branch, at=None).read(node_ids=[new_id], attributes=True)
    assert dict(on_branch[new_id].holders) == {NODE_HOLDER: branch_owners, name_holder: main_owners}
    on_default_branch = await OwnershipRepository(db=db, branch=default_branch, at=None).read(
        node_ids=[person.id], attributes=True
    )
    assert dict(on_default_branch[person.id].holders) == {NODE_HOLDER: main_owners, name_holder: main_owners}
    await verify_graph(db=db)


async def _field_owners(db: InfrahubDatabase, branch: Branch, node_id: str) -> dict[str | None, tuple[str, ...] | None]:
    stored = await OwnershipRepository(db=db, branch=branch, at=None).read(node_ids=[node_id])
    return {
        holder.identifier: state.owner_ids
        for holder, state in stored[node_id].holders.items()
        if holder.vertex is HolderVertex.FIELD_SET and holder.holds is HolderList.OWNERS
    }


@pytest.mark.parametrize(
    ("source_kind", "source_values", "source_field", "target_kind", "fields_mapping", "expected_identifiers"),
    [
        pytest.param(
            "TestconvPerson1",
            {},
            "favorite_car",
            "TestconvPerson2",
            {"age": {"data": {"attribute_value": 30}}, "worst_car": {"source_field": "favorite_car"}},
            {"person__favorite_car", "person__worst_car"},
            id="relationship-mapped-from-another-relationship",
        ),
        pytest.param(
            "TestconvPerson2", {"age": 30}, "worst_car", "TestconvPerson1", {}, set(), id="relationship-not-in-target"
        ),
    ],
)
@pytest.mark.parametrize("with_owners", [True, False], ids=["owners-and-sources", "only-sources"])
async def test_convert_object_type_gives_the_owners_and_sources_of_a_relationship_to_the_relationships_mapped_from_it(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    schemas_conversion: dict[str, Any],
    source_kind: str,
    source_values: dict[str, Any],
    source_field: str,
    target_kind: str,
    fields_mapping: dict[str, Any],
    expected_identifiers: set[str],
    with_owners: bool,
) -> None:
    registry.schema.register_schema(schema=SchemaRoot(**schemas_conversion), branch=default_branch.name)
    default_branch.update_schema_hash()
    group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
    await group.new(db=db, name="dc-emea")
    await group.save(db=db)
    car = await Node.init(db=db, schema="TestconvCar")
    await car.new(db=db, name="car")
    await car.save(db=db)
    person = await Node.init(db=db, schema=source_kind)
    await person.new(db=db, name="with-relationship-owners", **source_values, **{source_field: car})
    await person.save(db=db)
    holder = HolderKey.for_field(
        schema=registry.schema.get(name=source_kind, branch=default_branch, duplicate=False), field_name=source_field
    )
    assert holder is not None
    await _write_owners(
        db=db,
        branch=default_branch,
        node_id=person.id,
        states={
            holder.sources(): StoredOwnerState(owner_ids=(group.id,)),
            **({holder: StoredOwnerState(owner_ids=(group.id,))} if with_owners else {}),
        },
    )
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    result = await graphql(
        schema=gql_params.schema,
        source=CONVERT_OBJECT_TYPE_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"node_id": person.id, "target_kind": target_kind, "fields_mapping": fields_mapping},
    )

    assert result.errors is None
    assert result.data
    new_id = result.data["ConvertObjectType"]["node"]["id"]
    assert await _field_owners(db=db, branch=default_branch, node_id=new_id) == dict.fromkeys(
        expected_identifiers if with_owners else (), (group.id,)
    )
    stored = await OwnershipRepository(db=db, branch=default_branch, at=None).read(node_ids=[new_id])
    assert {
        holder.identifier: state.owner_ids
        for holder, state in stored[new_id].holders.items()
        if holder.holds == HolderList.SOURCES and holder.identifier is not None
    } == dict.fromkeys(expected_identifiers, (group.id,))


CONVERT_OBJECT_TYPE_MUTATION = """
mutation ConvertObjectType(
    $node_id: String!
    $target_kind: String!
    $fields_mapping: GenericScalar!
) {
    ConvertObjectType(data: {
        node_id: $node_id,
        target_kind: $target_kind,
        fields_mapping: $fields_mapping
    }) {
        ok
        node
    }
}
"""
