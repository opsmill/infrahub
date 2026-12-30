from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.schema import GenericSchemaAPI as SDKGenericSchema
from infrahub_sdk.schema import NodeSchemaAPI, validate_schema
from infrahub_sdk.uuidt import UUIDT

from infrahub.core.initialization import create_account
from infrahub.core.manager import NodeManager
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.query.node import MetadataOptions
from infrahub.core.registry import registry
from infrahub.core.schema import core_models
from infrahub.core.schema.basenode_schema import OPTIONAL_TEXT_FIELDS
from infrahub.core.timestamp import Timestamp
from infrahub.core.utils import count_relationships
from infrahub.database import InfrahubDatabase
from tests.helpers.schema_errors import dotted_path, error_paths
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient
    from infrahub_sdk.branch import BranchData

    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from tests.adapters.message_bus import BusSimulator
    from tests.conftest import TestHelper
    from tests.helpers.test_client import InfrahubTestClient


class TestLoadSchemaAPI(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def initial_dataset(
        self,
        db: InfrahubDatabase,
        initialize_registry: None,
        client: InfrahubClient,
        bus_simulator: BusSimulator,
        prefect_test_fixture: None,
    ) -> None:
        pass

    async def test_schema_load_endpoint_idempotent_simple(
        self, initial_dataset: str, client: InfrahubClient, helper: TestHelper, db: InfrahubDatabase
    ) -> None:
        creation = await client.schema.load(schemas=[helper.schema_file("infra_simple_01.json")])
        assert creation.schema_updated
        test_device = await client.schema.get(kind="TestDevice")
        attributes = {attrib.name: attrib.order_weight for attrib in test_device.attributes}
        relationships = {attrib.name: attrib.order_weight for attrib in test_device.relationships}
        assert attributes["name"] == 1000
        assert attributes["description"] == 900
        assert attributes["type"] == 3000
        assert relationships["interfaces"] == 450
        assert relationships["tags"] == 7000

        first_relationship_count = await count_relationships(db=db)
        update = await client.schema.load(schemas=[helper.schema_file("infra_simple_01.json")])
        assert not update.schema_updated
        updated_relationship_count = await count_relationships(db=db)

        assert first_relationship_count == updated_relationship_count

    async def test_schema_migration_updates_node_metadata(
        self,
        initial_dataset: str,
        client: InfrahubClient,
        helper: TestHelper,
        db: InfrahubDatabase,
        default_branch: Branch,
        admin_account: CoreAccount,
    ) -> None:
        """Test that schema migrations update node metadata (updated_at/by) correctly."""
        # Load initial schema
        await client.schema.load(schemas=[helper.schema_file("infra_simple_01.json")])

        # Create a TestDevice node
        device = await client.create(
            kind="TestDevice",
            name="metadata-test-device",
            type="router",
            role="router",
            status="active",
        )
        await device.save()
        device_id = device.id

        # Record time before schema change
        time_before_migration = Timestamp()

        # Modify schema to add a new attribute to TestDevice
        updated_schema = helper.schema_file("infra_simple_01.json")
        for node in updated_schema["nodes"]:
            if node["name"] == "Device" and node["namespace"] == "Test":
                node["attributes"].append({"name": "location", "kind": "Text", "optional": True})
                break

        # Load updated schema - this should trigger a migration
        update_result = await client.schema.load(schemas=[updated_schema])
        assert update_result.schema_updated

        # Query the node with metadata
        nodes = await NodeManager.get_many(
            db=db,
            ids=[device_id],
            branch=default_branch,
            include_metadata=MetadataQueryOptions(
                node_level=MetadataOptions.USER_TIMESTAMPS,
                attribute_level=MetadataOptions.USER_TIMESTAMPS,
            ),
        )
        node = nodes[device_id]

        # Verify node metadata was updated by the migration
        assert node._get_created_at() < time_before_migration
        assert node._get_created_by() == admin_account.id
        assert node._get_updated_at() > time_before_migration
        assert node._get_updated_by() == admin_account.id

        # Verify the new attribute exists and has proper metadata
        assert node.location._get_created_at() > time_before_migration
        assert node.location._get_created_by() == admin_account.id
        assert node.location._get_updated_at() == node.location._get_created_at()
        assert node.location._get_updated_by() == admin_account.id

    async def test_schema_load_with_absent_schema(
        self,
        initial_dataset: str,
        client: InfrahubClient,
        helper: TestHelper,
        db: InfrahubDatabase,
        default_branch: Branch,
    ) -> None:
        await client.schema.load(schemas=[helper.schema_file("infra_simple_01.json")])

        # get the organization schema
        schema_branch = registry.schema.get_schema_branch(name=default_branch.name)
        organization_schema = schema_branch.get_node(name="TestingOrganization", duplicate=False)
        tags_relationship = organization_schema.get_relationship(name="tags")
        description_attribute = organization_schema.get_attribute(name="description")

        # set the organization and relationships to absent
        updated_schema = helper.schema_file("infra_simple_01.json")
        for node in updated_schema["nodes"]:
            if node["name"] == "Organization" and node["namespace"] == "Testing":
                node["state"] = "absent"
                for rel in node["relationships"]:
                    rel["state"] = "absent"
                for attr in node["attributes"]:
                    if attr["name"] == "description":
                        attr["state"] = "absent"

        update = await client.schema.load(schemas=[updated_schema])
        assert update.schema_updated

        # try to get the organization schema
        org_schema_node = await NodeManager.get_one(db=db, id=organization_schema.get_id())
        assert org_schema_node is None
        # try to get the tags relationship
        tags_relationship_node = await NodeManager.get_one(db=db, id=tags_relationship.get_id())
        assert tags_relationship_node is None
        # try to get the description attribute
        description_attribute_node = await NodeManager.get_one(db=db, id=description_attribute.get_id())
        assert description_attribute_node is None

    async def test_schema_load_endpoint_idempotent_with_generics(
        self, initial_dataset: str, client: InfrahubClient, helper: TestHelper, db: InfrahubDatabase
    ) -> None:
        creation = await client.schema.load(schemas=[helper.schema_file("infra_w_generics_01.json")])
        assert creation.schema_updated
        assert creation.schema_updated
        first_relationship_count = await count_relationships(db=db)
        update = await client.schema.load(schemas=[helper.schema_file("infra_w_generics_01.json")])
        assert not update.schema_updated
        updated_relationship_count = await count_relationships(db=db)

        assert first_relationship_count == updated_relationship_count

        all_schemas = await client.schema.all(refresh=True)
        generic_schemas = [schema for schema in all_schemas.values() if isinstance(schema, SDKGenericSchema)]

        assert len(generic_schemas) == len(core_models["generics"]) + 1

    async def test_schema_load_existing_node_different_kind(
        self,
        initial_dataset: str,
        client: InfrahubClient,
        helper: TestHelper,
        db: InfrahubDatabase,
        default_branch: Branch,
    ) -> None:
        schema = registry.schema.get_schema_branch(name=default_branch.name)
        await registry.schema.load_schema_to_db(schema=schema, branch=default_branch, db=db, at=Timestamp())
        creation = await client.schema.load(schemas=[helper.schema_file("infra_simple_01.json")])
        assert not creation.errors

        modified_schema = helper.schema_file("infra_simple_01.json")
        modified_schema["nodes"].pop(0)
        modified_schema["generics"] = [
            {
                "name": "Device",
                "namespace": "Infra",
                "label": "A generic with the same kind as an existing node in the schema",
            }
        ]

        modification = await client.schema.load(schemas=[modified_schema])
        assert modification.errors
        assert modification.errors["errors"]
        assert len(modification.errors["errors"]) == 1
        error = modification.errors["errors"][0]
        assert (
            error["message"]
            == "InfraDevice already exist in the schema as a Node. Either rename it or delete the existing one."
        )
        assert error["extensions"]["code"] == 422

    async def test_schema_load_endpoint_valid_with_extensions(
        self,
        initial_dataset: str,
        client: InfrahubClient,
        helper: TestHelper,
        db: InfrahubDatabase,
        default_branch: Branch,
    ) -> None:
        schema = registry.schema.get_schema_branch(name=default_branch.name)
        await registry.schema.load_schema_to_db(schema=schema, branch=default_branch, db=db, at=Timestamp())
        simple = await client.schema.load(schemas=[helper.schema_file("infra_simple_01.json")])
        assert not simple.errors
        org_schema = registry.schema.get(name="TestingOrganization", branch=default_branch.name)
        initial_nbr_relationships = len(org_schema.relationships)

        extended_schema = await client.schema.load(schemas=[helper.schema_file("infra_w_extensions_01.json")])
        assert not extended_schema.errors
        assert extended_schema.schema_updated

        org_schema = registry.schema.get(name="TestingOrganization", branch=default_branch.name)
        assert len(org_schema.relationships) == initial_nbr_relationships + 1

    @pytest.fixture(scope="class")
    async def extension_branch(self, client: InfrahubClient) -> BranchData:
        return await client.branch.create(branch_name="extension_branch")

    @pytest.fixture(scope="class")
    async def load_extension_schema_00(self, client: InfrahubClient) -> None:
        start_schema_dict = {
            "version": "1.0",
            "generics": [
                {
                    "name": "Generic",
                    "namespace": "Thing",
                    "attributes": [{"kind": "Text", "name": "name"}],
                    "relationships": [
                        {
                            "cardinality": "many",
                            "kind": "Attribute",
                            "name": "interfaces",
                            "optional": True,
                            "peer": "TestInterface",
                        }
                    ],
                }
            ],
            "nodes": [
                {
                    "name": "Node",
                    "namespace": "Thing",
                    "inherit_from": ["ThingGeneric"],
                    "attributes": [
                        {"kind": "Text", "name": "description", "optional": True},
                    ],
                },
            ],
        }
        simple = await client.schema.load(schemas=[start_schema_dict])
        assert not simple.errors

    @pytest.fixture(scope="class")
    async def load_extension_schema_01(self, client: InfrahubClient, extension_branch: BranchData) -> None:
        extension_schema_dict = {
            "version": "1.0",
            "extensions": {
                "nodes": [
                    {
                        "kind": "ThingNode",
                        "attributes": [
                            {"kind": "Text", "name": "something", "optional": True},
                        ],
                        "relationships": [
                            {
                                "name": "devices",
                                "peer": "InfraDevice",
                                "kind": "Generic",
                                "cardinality": "many",
                                "optional": True,
                            }
                        ],
                    }
                ]
            },
        }
        extended_schema = await client.schema.load(branch=extension_branch.name, schemas=[extension_schema_dict])
        assert not extended_schema.errors
        assert extended_schema.schema_updated

    @pytest.fixture(scope="class")
    async def load_extension_schema_02(self, client: InfrahubClient, extension_branch: BranchData) -> None:
        extension_schema_dict = {
            "version": "1.0",
            "extensions": {
                "nodes": [
                    {
                        "kind": "ThingNode",
                        "attributes": [
                            {"kind": "Text", "name": "something_new", "optional": True},
                        ],
                        "relationships": [
                            {
                                "name": "devices_new",
                                "peer": "InfraDevice",
                                "identifier": "devices_new_thing",
                                "kind": "Generic",
                                "cardinality": "many",
                                "optional": True,
                            }
                        ],
                    }
                ]
            },
        }
        extended_schema = await client.schema.load(branch=extension_branch.name, schemas=[extension_schema_dict])
        assert not extended_schema.errors
        assert extended_schema.schema_updated

    @pytest.fixture(scope="class")
    async def load_extension_schema_03(
        self, db: InfrahubDatabase, client: InfrahubClient, extension_branch: BranchData
    ) -> None:
        generic_schema = registry.schema.get(name="ThingGeneric")
        retrieved_generic_schema = await NodeManager.get_one(db=db, id=generic_schema.get_id())
        schema_attrs = await retrieved_generic_schema.attributes.get(db=db)
        name_attr: Node | None = None
        for a in schema_attrs:
            schema_attr_peer = await a.get_peer(db)
            if schema_attr_peer.name.value == "name":
                name_attr = schema_attr_peer
                break
        if not name_attr:
            raise ValueError("Cannot find 'name' attribute on ThingGeneric")

        schema_dict = {
            "version": "1.0",
            "generics": [
                {
                    "name": "Generic",
                    "namespace": "Thing",
                    "attributes": [{"id": name_attr.id, "kind": "Text", "name": "hot_new_name"}],
                    "human_friendly_id": [],
                    "relationships": [
                        {
                            "cardinality": "many",
                            "kind": "Attribute",
                            "name": "interfaces",
                            "optional": True,
                            "peer": "TestInterface",
                        }
                    ],
                }
            ],
        }
        simple = await client.schema.load(schemas=[schema_dict], branch=extension_branch.name)
        assert not simple.errors

    async def test_schema_load_endpoint_valid_generic_with_extensions(
        self,
        initial_dataset: str,
        client: InfrahubClient,
        helper: TestHelper,
        db: InfrahubDatabase,
        default_branch: Branch,
        load_extension_schema_00: None,
        load_extension_schema_01: None,
        extension_branch: BranchData,
    ) -> None:
        node_schema = registry.schema.get(name="ThingNode", branch=default_branch.name)
        initial_nbr_relationships = len(node_schema.relationships)
        initial_nbr_attributes = len(node_schema.attributes)
        branch_name = extension_branch.name

        schema_branch = await registry.schema.load_schema_from_db(db=db, branch=branch_name)
        node_schema = schema_branch.get_node(name="ThingNode", duplicate=False)
        assert len(node_schema.relationships) == initial_nbr_relationships + 1
        assert len(node_schema.attributes) == initial_nbr_attributes + 1

        # check that the node schema on the database has the expected relationships and attributes on the branch
        assert set(node_schema.relationship_names) == {
            "devices",
            "interfaces",
            "profiles",
            "member_of_groups",
            "subscriber_of_groups",
        }
        assert set(node_schema.local_relationship_names) == {
            "devices",
            "profiles",
            "member_of_groups",
            "subscriber_of_groups",
        }
        assert set(node_schema.attribute_names) == {"name", "description", "something"}
        assert set(node_schema.local_attribute_names) == {"description", "something"}

        # check that the generic schema on the database has the expected relationships and attributes on the branch
        generic_schema = schema_branch.get_generic(name="ThingGeneric", duplicate=False)
        assert set(generic_schema.relationship_names) == {
            "interfaces",
            "profiles",
            "member_of_groups",
            "subscriber_of_groups",
        }
        assert generic_schema.attribute_names == ["name"]

    async def test_schema_load_endpoint_valid_generic_with_extension_updates(
        self,
        initial_dataset: str,
        client: InfrahubClient,
        helper: TestHelper,
        db: InfrahubDatabase,
        default_branch: Branch,
        load_extension_schema_02: None,
        extension_branch: BranchData,
    ) -> None:
        node_schema = registry.schema.get(name="ThingNode", branch=default_branch.name)
        initial_nbr_relationships = len(node_schema.relationships)
        initial_nbr_attributes = len(node_schema.attributes)
        branch_name = extension_branch.name

        schema_branch = await registry.schema.load_schema_from_db(db=db, branch=branch_name)
        node_schema = schema_branch.get_node(name="ThingNode", duplicate=False)
        assert len(node_schema.relationships) == initial_nbr_relationships + 2
        assert len(node_schema.attributes) == initial_nbr_attributes + 2

        # check that the node schema on the database has the expected relationships and attributes on the branch
        assert set(node_schema.relationship_names) == {
            "devices",
            "devices_new",
            "interfaces",
            "profiles",
            "member_of_groups",
            "subscriber_of_groups",
        }
        assert set(node_schema.local_relationship_names) == {
            "devices",
            "devices_new",
            "profiles",
            "member_of_groups",
            "subscriber_of_groups",
        }
        assert set(node_schema.attribute_names) == {"name", "description", "something", "something_new"}
        assert set(node_schema.local_attribute_names) == {"description", "something", "something_new"}

        # check that the generic schema on the database has the expected relationships and attributes on the branch
        generic_schema = schema_branch.get_generic(name="ThingGeneric", duplicate=False)
        assert set(generic_schema.relationship_names) == {
            "interfaces",
            "profiles",
            "member_of_groups",
            "subscriber_of_groups",
        }
        assert generic_schema.attribute_names == ["name"]

    async def test_schema_load_endpoint_valid_generic_with_generic_name_updates(
        self,
        initial_dataset: str,
        client: InfrahubClient,
        helper: TestHelper,
        db: InfrahubDatabase,
        default_branch: Branch,
        load_extension_schema_03: None,
        extension_branch: BranchData,
    ) -> None:
        node_schema = registry.schema.get(name="ThingNode", branch=default_branch.name)
        initial_nbr_relationships = len(node_schema.relationships)
        initial_nbr_attributes = len(node_schema.attributes)
        branch_name = extension_branch.name

        schema_branch = await registry.schema.load_schema_from_db(db=db, branch=branch_name)
        node_schema = schema_branch.get_node(name="ThingNode", duplicate=False)
        assert len(node_schema.relationships) == initial_nbr_relationships + 2
        assert len(node_schema.attributes) == initial_nbr_attributes + 2

        # check that the node schema on the database has the expected relationships and attributes on the branch
        assert set(node_schema.relationship_names) == {
            "devices",
            "devices_new",
            "interfaces",
            "profiles",
            "member_of_groups",
            "subscriber_of_groups",
        }
        assert set(node_schema.local_relationship_names) == {
            "devices",
            "devices_new",
            "profiles",
            "member_of_groups",
            "subscriber_of_groups",
        }
        assert set(node_schema.attribute_names) == {"hot_new_name", "description", "something", "something_new"}
        assert set(node_schema.local_attribute_names) == {"description", "something", "something_new"}

        # check that the generic schema on the database has the expected relationships and attributes on the branch
        generic_schema = schema_branch.get_generic(name="ThingGeneric", duplicate=False)
        assert set(generic_schema.relationship_names) == {
            "interfaces",
            "profiles",
            "member_of_groups",
            "subscriber_of_groups",
        }
        assert generic_schema.attribute_names == ["hot_new_name"]

    async def test_remove_optional_text_field_value(
        self,
        initial_dataset: str,
        client: InfrahubClient,
        helper: TestHelper,
        db: InfrahubDatabase,
        default_branch: Branch,
    ) -> None:
        schema_dict: dict[str, Any] = {
            "version": "1.0",
            "generics": [
                {
                    "name": "Location",
                    "namespace": "Test",
                    "hierarchical": True,
                    "attributes": [
                        {"name": "name", "kind": "Text", "unique": True},
                        {"name": "description", "kind": "Text", "optional": True},
                    ],
                }
            ],
            "nodes": [
                {
                    "name": "Continent",
                    "namespace": "Test",
                    "inherit_from": ["TestLocation"],
                },
                {
                    "name": "Country",
                    "namespace": "Test",
                    "inherit_from": ["TestLocation"],
                    "default_filter": "name__value",
                    "description": "test description",
                    "label": "MyPersonLabel",
                    "menu_placement": "menu value",
                    "documentation": "http://localhost",
                    "parent": "TestContinent",
                    "children": "TestContinent",
                },
                {
                    "name": "Shelf",
                    "namespace": "Test",
                    "attributes": [{"name": "name", "kind": "Text", "unique": True}],
                },
            ],
        }
        expected_after_empty_string = {
            "default_filter": None,
            "description": None,
            "label": "Country",
            "menu_placement": None,
            "documentation": None,
            "parent": "",
            "children": "",
        }
        assert expected_after_empty_string.keys() == OPTIONAL_TEXT_FIELDS.keys()

        country_schema_node: dict[str, Any] = schema_dict["nodes"][1]
        assert country_schema_node["name"] == "Country"
        for field_name in OPTIONAL_TEXT_FIELDS:
            assert field_name in country_schema_node

        creation = await client.schema.load(schemas=[schema_dict])
        assert creation.schema_updated
        assert not creation.errors

        schema = await client.schema.get(kind="TestCountry", refresh=True)
        assert isinstance(schema, NodeSchemaAPI)
        assert schema.default_filter == "name__value"
        assert schema.description == "test description"
        assert schema.label == "MyPersonLabel"
        assert schema.menu_placement == "menu value"
        assert schema.documentation == "http://localhost"
        assert schema.parent == "TestContinent"
        assert schema.children == "TestContinent"

        for field_name in OPTIONAL_TEXT_FIELDS:
            country_schema_node[field_name] = ""
        # A kind outside a hierarchy accepts an empty parent, which restricts nothing.
        schema_dict["nodes"][2]["parent"] = ""

        creation = await client.schema.load(schemas=[schema_dict])
        assert creation.schema_updated
        assert not creation.errors

        schema = await client.schema.get(kind="TestCountry", refresh=True)
        assert isinstance(schema, NodeSchemaAPI)
        assert {field_name: getattr(schema, field_name) for field_name in OPTIONAL_TEXT_FIELDS} == (
            expected_after_empty_string
        )
        shelf_schema = await client.schema.get(kind="TestShelf", refresh=True)
        assert isinstance(shelf_schema, NodeSchemaAPI)
        assert (shelf_schema.hierarchy, shelf_schema.parent) == (None, "")

    async def test_schema_load_accepts_read_level_field_and_warns(
        self,
        initial_dataset: str,
        test_client: InfrahubTestClient,
        api_admin_token: str,
    ) -> None:
        """Accept a payload carrying a read-level field and report it as a warning."""
        payload = {
            "schemas": [
                {
                    "version": "1.0",
                    "nodes": [
                        {
                            "name": "Device",
                            "namespace": "Test",
                            "attributes": [{"name": "name", "kind": "Text", "inherited": True}],
                        }
                    ],
                }
            ]
        }

        response = await test_client.post(
            "/api/schema/load",
            json=payload,
            headers={"X-INFRAHUB-KEY": api_admin_token},
        )

        assert response.status_code == 200
        warnings = response.json()["warnings"]
        assert [warning["message"] for warning in warnings] == [
            "'inherited' is a read-only field, the submitted value is ignored"
        ]
        assert warnings[0]["kinds"] == [{"kind": "TestDevice", "field": "name"}]

    async def test_schema_load_rejects_unknown_field(
        self,
        initial_dataset: str,
        test_client: InfrahubTestClient,
        api_admin_token: str,
    ) -> None:
        """Reject a payload carrying a field the contract does not know, naming the field."""
        payload = {
            "schemas": [
                {
                    "version": "1.0",
                    "nodes": [
                        {
                            "name": "Device",
                            "namespace": "Test",
                            "attributes": [{"name": "name", "kind": "Text", "not_a_real_field": "value"}],
                        }
                    ],
                }
            ]
        }

        response = await test_client.post(
            "/api/schema/load",
            json=payload,
            headers={"X-INFRAHUB-KEY": api_admin_token},
        )

        assert response.status_code == 422
        assert error_paths(response.json()["detail"]) == [
            (
                "body.schemas[0].nodes[0].attributes[0].not_a_real_field",
                "value",
                "Unknown field, it is not part of the schema",
            )
        ]

    async def test_schema_load_rejects_out_of_enum_attribute_kind(
        self,
        initial_dataset: str,
        test_client: InfrahubTestClient,
        api_admin_token: str,
    ) -> None:
        """Reject a payload setting attribute `kind` to a non-existent value, naming field and value."""
        payload = {
            "schemas": [
                {
                    "version": "1.0",
                    "nodes": [
                        {
                            "name": "Device",
                            "namespace": "Test",
                            "attributes": [{"name": "name", "kind": "NotARealKind"}],
                        }
                    ],
                }
            ]
        }

        response = await test_client.post(
            "/api/schema/load",
            json=payload,
            headers={"X-INFRAHUB-KEY": api_admin_token},
        )

        assert response.status_code == 422
        detail = response.json()["detail"]
        assert len(detail) == 1, detail
        # The invalid kind fails the attribute discriminator, so the location stops at the attribute.
        assert dotted_path(loc=detail[0]["loc"]) == "body.schemas[0].nodes[0].attributes[0]"
        assert detail[0]["input"] == {"name": "name", "kind": "NotARealKind"}
        assert "Input tag 'NotARealKind' found using 'kind' does not match any of the expected tags" in detail[0]["msg"]

    async def test_schema_load_accepts_read_level_field_in_extensions(
        self,
        initial_dataset: str,
        test_client: InfrahubTestClient,
        api_admin_token: str,
    ) -> None:
        """Accept an extension attribute carrying a read-level field, and report it as a warning."""
        # Define a fresh node (no existing instances) so the extension is applicable, then extend it
        # with an optional attribute carrying a read-level field.
        base = {
            "schemas": [
                {
                    "version": "1.0",
                    "nodes": [
                        {"name": "Gadget", "namespace": "Test", "attributes": [{"name": "name", "kind": "Text"}]}
                    ],
                }
            ]
        }
        base_response = await test_client.post(
            "/api/schema/load",
            json=base,
            headers={"X-INFRAHUB-KEY": api_admin_token},
        )
        assert base_response.status_code == 200

        payload = {
            "schemas": [
                {
                    "version": "1.0",
                    "extensions": {
                        "nodes": [
                            {
                                "kind": "TestGadget",
                                "attributes": [{"name": "extra", "kind": "Text", "optional": True, "inherited": True}],
                            }
                        ]
                    },
                }
            ]
        }

        response = await test_client.post(
            "/api/schema/load",
            json=payload,
            headers={"X-INFRAHUB-KEY": api_admin_token},
        )

        assert response.status_code == 200
        assert [warning["message"] for warning in response.json()["warnings"]] == [
            "'inherited' is a read-only field, the submitted value is ignored"
        ]

    async def test_schema_load_rejects_out_of_enum_relationship_cardinality(
        self,
        initial_dataset: str,
        test_client: InfrahubTestClient,
        api_admin_token: str,
    ) -> None:
        """Reject a relationship whose `cardinality` is outside its allowed set, naming field and value."""
        payload = {
            "schemas": [
                {
                    "version": "1.0",
                    "nodes": [
                        {
                            "name": "Device",
                            "namespace": "Test",
                            "attributes": [{"name": "name", "kind": "Text"}],
                            "relationships": [
                                {"name": "peers", "peer": "TestDevice", "cardinality": "both", "optional": True}
                            ],
                        }
                    ],
                }
            ]
        }

        response = await test_client.post(
            "/api/schema/load",
            json=payload,
            headers={"X-INFRAHUB-KEY": api_admin_token},
        )

        assert response.status_code == 422
        assert error_paths(response.json()["detail"]) == [
            ("body.schemas[0].nodes[0].relationships[0].cardinality", "both", "Input should be 'one' or 'many'")
        ]

    async def test_stored_schema_with_read_level_field_reads_back(
        self,
        initial_dataset: str,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        default_branch: Branch,
    ) -> None:
        """A stored schema containing now-`read` fields reads back without error.

        Loading a generic and a node that inherits from it produces read-level fields the user
        never submitted (`used_by` on the generic, `inherited` on the node's inherited attribute).
        Reading the stored schema back must succeed and expose those fields.
        """
        schema_dict = {
            "version": "1.0",
            "generics": [
                {
                    "name": "Animal",
                    "namespace": "Test",
                    "attributes": [{"name": "name", "kind": "Text"}],
                }
            ],
            "nodes": [
                {
                    "name": "Dog",
                    "namespace": "Test",
                    "inherit_from": ["TestAnimal"],
                    "attributes": [{"name": "breed", "kind": "Text", "optional": True}],
                }
            ],
        }
        creation = await client.schema.load(schemas=[schema_dict])
        assert not creation.errors

        response = await test_client.get("/api/schema", headers={"X-INFRAHUB-KEY": api_admin_token})
        assert response.status_code == 200
        schema = response.json()

        generics = {item["kind"]: item for item in schema["generics"]}
        assert generics["TestAnimal"]["used_by"] == ["TestDog"]

        nodes = {item["kind"]: item for item in schema["nodes"]}
        dog = nodes["TestDog"]
        inherited_attributes = {attr["name"] for attr in dog["attributes"] if attr["inherited"]}
        assert inherited_attributes == {"name"}
        assert {attr["name"] for attr in dog["attributes"]} == {"name", "breed"}

    async def test_schema_read_from_the_api_loads_back(
        self,
        initial_dataset: str,
        test_client: InfrahubTestClient,
        api_admin_token: str,
    ) -> None:
        """A generic and a node read from the API, with an id and a null `migrate` on every element, load back."""
        headers = {"X-INFRAHUB-KEY": api_admin_token}
        response = await test_client.get("/api/schema", headers=headers)
        assert response.status_code == 200
        schema = response.json()
        generic = next(item for item in schema["generics"] if item["kind"] == "TestAnimal")
        node = next(item for item in schema["nodes"] if item["kind"] == "TestDog")
        inherited = next(attribute for attribute in node["attributes"] if attribute["inherited"])
        assert (node["id"] is not None, node["migrate"], inherited["migrate"]) == (True, None, None)

        response = await test_client.post(
            "/api/schema/load",
            json={"schemas": [{"version": "1.0", "generics": [generic], "nodes": [node]}]},
            headers=headers,
        )

        assert response.status_code == 200, response.text

    async def test_schema_load_id_cannot_bypass_authorization(
        self,
        initial_dataset: str,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        helper: TestHelper,
        db: InfrahubDatabase,
        default_branch: Branch,
    ) -> None:
        """An `id` in a payload cannot rename/delete an object the caller may not modify.

        A caller without schema-management permission cannot mutate an existing object by
        carrying its `id`: authorization is enforced before any id-driven mutation, so the
        object is neither renamed nor deleted regardless of the id supplied.
        """
        # Seed an object as admin so there is an existing object with a stable id.
        await client.schema.load(schemas=[helper.schema_file("infra_simple_01.json")])
        existing = registry.schema.get(name="TestDevice", branch=default_branch.name)
        existing_id = existing.id
        assert existing_id

        # A fresh account in no group has no schema-management permission.
        unprivileged_token = str(UUIDT())
        await create_account(db=db, name="no_schema_perm", password="testing_password", token_value=unprivileged_token)

        payload = {
            "schemas": [
                {
                    "version": "1.0",
                    "nodes": [
                        {
                            "id": existing_id,
                            "name": "DeviceRenamed",
                            "namespace": "Test",
                            "attributes": [{"name": "name", "kind": "Text"}],
                        }
                    ],
                }
            ]
        }
        response = await test_client.post(
            "/api/schema/load",
            json=payload,
            headers={"X-INFRAHUB-KEY": unprivileged_token},
        )

        assert response.status_code == 403
        assert response.json()["errors"][0]["message"] == "You are not allowed to manage the schema"

        # The targeted object was neither renamed nor deleted.
        still_present = registry.schema.get(name="TestDevice", branch=default_branch.name)
        assert still_present.id == existing_id
        assert still_present.name == "Device"
        assert still_present.namespace == "Test"
        assert not registry.schema.has(name="TestDeviceRenamed", branch=default_branch.name)

    async def test_write_contract_parity_sdk_offline_vs_load_endpoint(
        self,
        initial_dataset: str,
        test_client: InfrahubTestClient,
        api_admin_token: str,
    ) -> None:
        """The same payload yields the same verdict offline (SDK) and via POST /api/schema/load.

        A valid payload passes both; a payload carrying a read-level field is accepted by both with
        the same warning; an unknown field and an out-of-enum value are rejected by both, and the
        server's rejection response carries the location, value and reason the SDK reports offline.
        """
        valid_schema_root = {
            "version": "1.0",
            "nodes": [
                {
                    "name": "Device",
                    "namespace": "Test",
                    "attributes": [{"name": "name", "kind": "Text"}],
                }
            ],
        }
        tolerated_schema_root = {
            "version": "1.0",
            "nodes": [
                {
                    "name": "Device",
                    "namespace": "Test",
                    "attributes": [{"name": "name", "kind": "Text", "inherited": True}],
                }
            ],
        }
        unknown_field_schema_root = {
            "version": "1.0",
            "nodes": [
                {
                    "name": "Device",
                    "namespace": "Test",
                    "attributes": [{"name": "name", "kind": "Text", "not_a_real_field": "value"}],
                }
            ],
        }
        invalid_schema_root = {
            "version": "1.0",
            "nodes": [
                {
                    "name": "Device",
                    "namespace": "Test",
                    "attributes": [{"name": "name", "kind": "NotARealKind"}],
                }
            ],
        }

        # Valid payload: SDK offline verdict is "valid" and the server accepts it.
        offline_valid = validate_schema(schema=valid_schema_root)
        assert offline_valid.valid is True
        response_valid = await test_client.post(
            "/api/schema/load",
            json={"schemas": [valid_schema_root]},
            headers={"X-INFRAHUB-KEY": api_admin_token},
        )
        assert response_valid.status_code == 200

        # Read-level field: accepted by both, and both name it as a warning rather than an error.
        offline_tolerated = validate_schema(schema=tolerated_schema_root)
        assert offline_tolerated.valid is True
        assert [warning.name for warning in offline_tolerated.warnings] == ["inherited"]
        response_tolerated = await test_client.post(
            "/api/schema/load",
            json={"schemas": [tolerated_schema_root]},
            headers={"X-INFRAHUB-KEY": api_admin_token},
        )
        assert response_tolerated.status_code == 200
        assert [warning["message"] for warning in response_tolerated.json()["warnings"]] == [
            "'inherited' is a read-only field, the submitted value is ignored"
        ]

        # Unknown field: SDK offline verdict is "invalid" and the server rejects it (422) with an
        # error located on the same field, carrying the same value and reason.
        offline_unknown = validate_schema(schema=unknown_field_schema_root)
        assert offline_unknown.valid is False
        assert len(offline_unknown.errors) == 1, offline_unknown.messages
        unknown_error = offline_unknown.errors[0]
        response_unknown = await test_client.post(
            "/api/schema/load",
            json={"schemas": [unknown_field_schema_root]},
            headers={"X-INFRAHUB-KEY": api_admin_token},
        )
        assert response_unknown.status_code == 422
        assert error_paths(response_unknown.json()["detail"]) == [
            (f"body.schemas[0].{unknown_error.field}", unknown_error.input, unknown_error.reason)
        ]

        # Out-of-enum value: SDK offline verdict is "invalid" and the server rejects it (422) with
        # an error located where the SDK located it, carrying the same value and reason.
        offline_invalid = validate_schema(schema=invalid_schema_root)
        assert offline_invalid.valid is False
        assert len(offline_invalid.errors) == 1, offline_invalid.messages
        offline_error = offline_invalid.errors[0]
        assert offline_error.field == "nodes[0].attributes[0]", offline_error.message
        assert "NotARealKind" in offline_error.reason, offline_error.reason
        response_invalid = await test_client.post(
            "/api/schema/load",
            json={"schemas": [invalid_schema_root]},
            headers={"X-INFRAHUB-KEY": api_admin_token},
        )
        assert response_invalid.status_code == 422
        assert error_paths(response_invalid.json()["detail"]) == [
            (f"body.schemas[0].{offline_error.field}", offline_error.input, offline_error.reason)
        ]


def _versioned_device_schema(infrahub_version: str | None) -> dict:
    schema: dict = {
        "version": "1.0",
        "nodes": [
            {
                "name": "VersionedDevice",
                "namespace": "Test",
                "attributes": [{"name": "name", "kind": "Text", "unique": True}],
            }
        ],
    }
    if infrahub_version is not None:
        schema["infrahub_version"] = infrahub_version
    return schema


class TestLoadSchemaWithInfrahubVersion(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def initial_dataset(
        self,
        db: InfrahubDatabase,
        initialize_registry: None,
        client: InfrahubClient,
        bus_simulator: BusSimulator,
        prefect_test_fixture: None,
    ) -> None:
        pass

    async def test_schema_check_ignores_infrahub_version(
        self,
        initial_dataset: str,
        test_client: InfrahubTestClient,
        api_admin_token: str,
    ) -> None:
        with_version = await test_client.post(
            "/api/schema/check",
            json={"schemas": [_versioned_device_schema(infrahub_version="1.0.0")]},
            headers={"X-INFRAHUB-KEY": api_admin_token},
        )
        without_version = await test_client.post(
            "/api/schema/check",
            json={"schemas": [_versioned_device_schema(infrahub_version=None)]},
            headers={"X-INFRAHUB-KEY": api_admin_token},
        )

        assert with_version.status_code == 202, with_version.text
        assert without_version.status_code == 202, without_version.text
        assert with_version.json()["warnings"] == []
        assert with_version.json()["diff"] == without_version.json()["diff"]

    async def test_schema_load_ignores_infrahub_version(
        self,
        initial_dataset: str,
        test_client: InfrahubTestClient,
        api_admin_token: str,
    ) -> None:
        with_version = await test_client.post(
            "/api/schema/load",
            json={"schemas": [_versioned_device_schema(infrahub_version="1.0.0")]},
            headers={"X-INFRAHUB-KEY": api_admin_token},
        )
        without_version = await test_client.post(
            "/api/schema/load",
            json={"schemas": [_versioned_device_schema(infrahub_version=None)]},
            headers={"X-INFRAHUB-KEY": api_admin_token},
        )

        assert with_version.status_code == 200, with_version.text
        assert with_version.json()["warnings"] == []
        assert with_version.json()["schema_updated"] is True
        assert without_version.status_code == 200, without_version.text
        assert without_version.json()["schema_updated"] is False
        assert without_version.json()["hash"] == with_version.json()["hash"]
