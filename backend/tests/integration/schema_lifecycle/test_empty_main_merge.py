from dataclasses import dataclass
from enum import Enum
from typing import Any

import pytest
from infrahub_sdk.client import InfrahubClient

from infrahub.core import registry
from infrahub.core.branch.models import Branch
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.models import HashableModelDiff, SchemaDiff
from infrahub.core.node import Node
from infrahub.database import InfrahubDatabase
from infrahub.proposed_change.constants import ProposedChangeState
from tests.constants import TestKind
from tests.helpers.schema import DEVICE_SCHEMA, LOCATION_SCHEMA
from tests.helpers.test_app import TestInfrahubApp

PROPOSED_CHANGE_CREATE = """
mutation ProposedChange(
  $name: String!,
  $source_branch: String!,
  $destination_branch: String!,
	) {
  CoreProposedChangeCreate(
    data: {
      name: {value: $name},
      source_branch: {value: $source_branch},
      destination_branch: {value: $destination_branch}
    }
  ) {
    object {
      id
    }
  }
}
"""

PROPOSED_CHANGE_UPDATE = """
mutation UpdateProposedChange(
    $proposed_change_id: String!,
    $state: String
  ) {
  CoreProposedChangeUpdate(data:
    {
      id: $proposed_change_id,
      state: {value: $state}
    }
  ) {
    ok
  }
}
"""

DIFF_TREE_QUERY = """
query GetDiffTree($branch: String){
    DiffTree (branch: $branch, filters: {status: {excludes: UNCHANGED}}) {
        base_branch
        diff_branch
        from_time
        to_time
        num_added
        num_removed
        num_updated
        num_conflicts
        num_untracked_base_changes
        num_untracked_diff_changes
        nodes {
            uuid
            kind
            label
            last_changed_at
            status
            parent {
              uuid
              kind
              relationship_name
            }
            contains_conflict
            num_added
            num_removed
            num_updated
            num_conflicts
            attributes {
                name
                last_changed_at
                status
                num_added
                num_removed
                num_updated
                num_conflicts
                contains_conflict
                conflict {
                    uuid
                    base_branch_action
                    base_branch_value
                    base_branch_changed_at
                    base_branch_label
                    diff_branch_action
                    diff_branch_value
                    diff_branch_changed_at
                    diff_branch_label
                    selected_branch
                }
                properties {
                    property_type
                    last_changed_at
                    previous_value
                    new_value
                    previous_label
                    new_label
                    status
                    conflict {
                        uuid
                        base_branch_action
                        base_branch_value
                        base_branch_changed_at
                        base_branch_label
                        diff_branch_action
                        diff_branch_value
                        diff_branch_changed_at
                        diff_branch_label
                        selected_branch
                    }
                }
            }
            relationships {
                name
                last_changed_at
                status
                cardinality
                contains_conflict
                elements {
                    status
                    peer_id
                    last_changed_at
                    contains_conflict
                    conflict {
                        uuid
                        base_branch_action
                        base_branch_changed_at
                        base_branch_value
                        base_branch_label
                        diff_branch_action
                        diff_branch_value
                        diff_branch_changed_at
                        diff_branch_label
                        selected_branch
                    }
                    properties {
                        property_type
                        last_changed_at
                        previous_value
                        new_value
                        previous_label
                        new_label
                        status
                        conflict {
                            uuid
                            base_branch_action
                            base_branch_value
                            base_branch_changed_at
                            base_branch_label
                            diff_branch_action
                            diff_branch_value
                            diff_branch_changed_at
                            diff_branch_label
                            selected_branch
                        }
                    }
                }
            }
        }
    }
}
"""


@dataclass(frozen=True)
class SchemaDifference:
    path: str
    """The kind, then the section and the name of the attribute or relationship when the property is on one."""

    property_name: str
    action: str


def _model_differences(path: str, diff: HashableModelDiff) -> list[SchemaDifference]:
    differences: list[SchemaDifference] = []
    for action, entries in (("added", diff.added), ("changed", diff.changed), ("removed", diff.removed)):
        for name, nested in entries.items():
            if nested is None:
                differences.append(SchemaDifference(path=path, property_name=name, action=action))
            else:
                differences.extend(_model_differences(path=f"{path}/{name}", diff=nested))
    return differences


def _schema_differences(diff: SchemaDiff) -> list[SchemaDifference]:
    """Return each property that differs between two schemas, and each kind that only one of them holds."""
    differences = [
        SchemaDifference(path=kind, property_name="", action=action)
        for action, kinds in (("added", diff.added), ("removed", diff.removed))
        for kind in kinds
    ]
    for kind, kind_diff in diff.changed.items():
        differences.extend(_model_differences(path=kind, diff=kind_diff))
    return differences


MERGED_SCHEMA_PATHS: list[str] = [
    "TestingContinent",
    "TestingContinent/relationships/children",
    "TestingContinent/relationships/member_of_groups",
    "TestingContinent/relationships/parent",
    "TestingContinent/relationships/subscriber_of_groups",
    "TestingCountry",
    "TestingCountry/attributes/code",
    "TestingCountry/attributes/slug",
    "TestingCountry/relationships/children",
    "TestingCountry/relationships/member_of_groups",
    "TestingCountry/relationships/parent",
    "TestingCountry/relationships/subscriber_of_groups",
    "TestingDevice",
    "TestingDevice/attributes/airflow",
    "TestingDevice/attributes/height",
    "TestingDevice/attributes/manufacturer",
    "TestingDevice/attributes/name",
    "TestingDevice/attributes/part_number",
    "TestingDevice/attributes/weight",
    "TestingDevice/relationships/member_of_groups",
    "TestingDevice/relationships/subscriber_of_groups",
    "TestingInterface",
    "TestingInterface/attributes/enabled",
    "TestingInterface/attributes/name",
    "TestingInterface/relationships/device",
    "TestingInterface/relationships/member_of_groups",
    "TestingInterface/relationships/subscriber_of_groups",
    "TestingInterfaceHolder",
    "TestingInterfaceHolder/relationships/interfaces",
    "TestingInterfaceHolder/relationships/member_of_groups",
    "TestingInterfaceHolder/relationships/subscriber_of_groups",
    "TestingLocation",
    "TestingLocation/attributes/code",
    "TestingLocation/attributes/description",
    "TestingLocation/attributes/name",
    "TestingLocation/attributes/shortname",
    "TestingLocation/relationships/children",
    "TestingLocation/relationships/member_of_groups",
    "TestingLocation/relationships/parent",
    "TestingLocation/relationships/subscriber_of_groups",
    "TestingPhysicalInterface",
    "TestingPhysicalInterface/attributes/phys_type",
    "TestingPhysicalInterface/relationships/member_of_groups",
    "TestingPhysicalInterface/relationships/sfp",
    "TestingPhysicalInterface/relationships/subscriber_of_groups",
    "TestingSfp",
    "TestingSfp/attributes/part_number",
    "TestingSfp/attributes/phys_type",
    "TestingSfp/attributes/serial_number",
    "TestingSfp/relationships/interface",
    "TestingSfp/relationships/member_of_groups",
    "TestingSfp/relationships/subscriber_of_groups",
    "TestingSite",
    "TestingSite/attributes/slug",
    "TestingSite/relationships/children",
    "TestingSite/relationships/member_of_groups",
    "TestingSite/relationships/parent",
    "TestingSite/relationships/subscriber_of_groups",
    "TestingVirtualInterface",
    "TestingVirtualInterface/relationships/member_of_groups",
    "TestingVirtualInterface/relationships/subscriber_of_groups",
]
"""Each kind, attribute and relationship that the merge saves on the default branch, whose ID differs from the branch."""


class TestProposedChangeOnEmptyMain(TestInfrahubApp):
    """Test adding schema and data on branch and merging it into a fresh default branch."""

    @pytest.fixture(scope="class")
    async def stored_core_schema(self, db: InfrahubDatabase, default_branch: Branch, initialize_registry: None) -> None:
        """Store the schema of the default branch in the database, as an installed instance holds it."""
        schema_branch = registry.schema.get_schema_branch(name=default_branch.name)
        await registry.schema.update_schema_branch(
            db=db, schema=schema_branch.duplicate(), branch=default_branch.name, update_db=True
        )

    @pytest.fixture(scope="class")
    async def branch(self, db: InfrahubDatabase, stored_core_schema: None) -> Branch:
        return await create_branch(db=db, branch_name="branch")

    @pytest.fixture(scope="class")
    async def branch_schema(self, client: InfrahubClient, branch: Branch) -> None:
        combined_schema = DEVICE_SCHEMA.model_copy(deep=True)
        combined_schema.nodes.extend(LOCATION_SCHEMA.nodes)
        combined_schema.generics.extend(LOCATION_SCHEMA.generics)
        combined_schema.version = "1.0"
        response = await client.schema.load(
            schemas=[combined_schema.model_dump(exclude_unset=True)], branch=branch.name
        )
        assert response.errors == {}

    @pytest.fixture(scope="class")
    async def branch_data(self, db: InfrahubDatabase, branch: Branch, branch_schema: None) -> dict[str, Node]:
        node_map: dict[str, Node] = {}

        # load data using template
        device_template: Node = await Node.init(schema=f"Template{TestKind.DEVICE}", db=db, branch=branch)
        await device_template.new(
            db=db, template_name="MX204 Router", manufacturer="Juniper", height=1, weight=6, airflow="Front to rear"
        )
        await device_template.save(db=db)
        node_map["device_template"] = device_template

        device: Node = await Node.init(db=db, schema=TestKind.DEVICE, branch=branch)
        await device.new(db=db, name="device-01", object_template={"id": device_template.id})
        await device.save(db=db)
        node_map["device"] = device

        # load data using profile
        interface = await Node.init(db=db, branch=branch, schema=TestKind.PHYSICAL_INTERFACE)
        await interface.new(db=db, name="interface1", device=device, phys_type="SFP (1GE)")
        await interface.save(db=db)
        node_map["interface"] = interface
        sfp_profile = await Node.init(db=db, branch=branch, schema=f"Profile{TestKind.SFP}")
        await sfp_profile.new(db=db, profile_name="sfp_part_number", part_number="12345")
        await sfp_profile.save(db=db)
        node_map["sfp_profile"] = sfp_profile
        sfp = await Node.init(db=db, branch=branch, schema=TestKind.SFP)
        await sfp.new(
            db=db,
            interface=interface,
            phys_type="SFP (1GE)",
            serial_number="54321",
            profiles=[sfp_profile],
        )
        await sfp.save(db=db)
        node_map["sfp"] = sfp

        # load hierarchical data
        continent_map = {"antartica": ["mcmurdough", "south_pole"], "pacific": ["midway", "bikini"]}
        for continent, countries in continent_map.items():
            continent_node = await Node.init(db=db, branch=branch, schema="TestingContinent")
            await continent_node.new(db=db, name=continent, shortname=continent[:3].upper())
            await continent_node.save(db=db)
            node_map[continent] = continent_node

            for country in countries:
                country_node = await Node.init(db=db, branch=branch, schema="TestingCountry")
                await country_node.new(db=db, name=country, shortname=country[:3].upper(), parent=continent)
                await country_node.save(db=db)
                node_map[f"{continent}-{country}"] = country_node

                site_name = f"{continent}-{country}-r1"
                site_node = await Node.init(db=db, branch=branch, schema="TestingSite")
                await site_node.new(
                    db=db, name=site_name, shortname=f"{continent[:2]}-{country[:2]}-r1", parent=country
                )
                await site_node.save(db=db)
                node_map[site_name] = site_node

        return node_map

    @pytest.fixture(scope="class")
    async def proposed_change_id(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        branch: Branch,
        branch_data: dict[str, Node],
    ) -> str:
        result = await client.execute_graphql(
            query=PROPOSED_CHANGE_CREATE,
            variables={
                "name": "pc1",
                "source_branch": branch.name,
                "destination_branch": default_branch.name,
            },
        )
        return result["CoreProposedChangeCreate"]["object"]["id"]

    def _get_diff_node_attribute_values(self, diff_node: dict[str, Any]) -> dict[str, Any]:
        diff_attribute_values_by_name = {}
        for diff_attribute in diff_node["attributes"]:
            name = diff_attribute["name"]
            for diff_property in diff_attribute["properties"]:
                if diff_property["property_type"] == "HAS_VALUE":
                    diff_attribute_values_by_name[name] = diff_property["new_value"]
        return diff_attribute_values_by_name

    async def test_retrieve_diff(
        self,
        client: InfrahubClient,
        default_branch: Branch,
        branch: Branch,
        branch_data: dict[str, Node],
        proposed_change_id: str,
    ) -> None:
        result = await client.execute_graphql(
            query=DIFF_TREE_QUERY,
            variables={"branch": branch.name},
        )

        assert result["DiffTree"]
        diff_nodes_by_uuid = {n["uuid"]: n for n in result["DiffTree"]["nodes"]}
        branch_data_uuids = {n.id: n for n in branch_data.values()}
        assert set(branch_data_uuids.keys()) <= set(diff_nodes_by_uuid.keys())

        # verify device created with template
        device_uuid = branch_data["device"].id
        device_attr_values = self._get_diff_node_attribute_values(diff_nodes_by_uuid[device_uuid])
        assert device_attr_values == {
            "name": "device-01",
            "manufacturer": "Juniper",
            "height": "1",
            "weight": "6",
            "part_number": "NULL",
            "airflow": "Front to rear",
            "human_friendly_id": '["device-01"]',
            "display_label": "NULL",
        }

        # verify sfp created with profile
        sfp_uuid = branch_data["sfp"].id
        sfp_diff_node = diff_nodes_by_uuid[sfp_uuid]
        sfp_attr_values = self._get_diff_node_attribute_values(sfp_diff_node)
        assert sfp_attr_values == {
            "display_label": "NULL",
            "human_friendly_id": '["SFP (1GE)","54321"]',
            "phys_type": "SFP (1GE)",
            "serial_number": "54321",
            # no part number here because it only exists in the profile at the database level
            "part_number": "NULL",
        }
        # verify parent relationship
        assert sfp_diff_node["parent"] == {
            "uuid": branch_data["interface"].id,
            "kind": TestKind.PHYSICAL_INTERFACE,
            "relationship_name": "sfp",
        }

        # verify hierarchy data
        continent_map = {
            "antartica": ["antartica-mcmurdough", "antartica-south_pole"],
            "pacific": ["pacific-midway", "pacific-bikini"],
        }
        for continent_name, country_names in continent_map.items():
            continent_uuid = branch_data[continent_name].id
            continent_node = diff_nodes_by_uuid[continent_uuid]
            assert continent_node["parent"] is None

            for country_name in country_names:
                country_uuid = branch_data[country_name].id
                country_node = diff_nodes_by_uuid[country_uuid]
                assert country_node["parent"] == {
                    "uuid": continent_uuid,
                    "kind": TestKind.CONTINENT,
                    "relationship_name": "children",
                }

                site_name = f"{country_name}-r1"
                site_uuid = branch_data[site_name].id
                site_node = diff_nodes_by_uuid[site_uuid]
                assert site_node["parent"] == {
                    "uuid": country_uuid,
                    "kind": TestKind.COUNTRY,
                    "relationship_name": "children",
                }

    async def test_merge_proposed_change(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        branch: Branch,
        branch_data: dict[str, Node],
        proposed_change_id: str,
    ) -> None:
        # merge proposed change
        result = await client.execute_graphql(
            query=PROPOSED_CHANGE_UPDATE,
            variables={
                "proposed_change_id": proposed_change_id,
                "state": ProposedChangeState.MERGED.value,
            },
        )
        assert result["CoreProposedChangeUpdate"]["ok"]

        # verify the schemas match: the merge saves the schema by kind and name, so only the vertex IDs differ
        branch_schema_branch = await registry.schema.load_schema_from_db(db=db, branch=branch)
        default_schema_branch = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
        schema_differences = _schema_differences(branch_schema_branch.diff(other=default_schema_branch))
        assert sorted(schema_differences, key=lambda difference: difference.path) == [
            SchemaDifference(path=path, property_name="id", action="changed") for path in MERGED_SCHEMA_PATHS
        ]

        # verify data on main
        node_uuids = [n.id for n in branch_data.values()]
        branch_node_map = await NodeManager.get_many(db=db, branch=branch, ids=node_uuids, prefetch_relationships=True)
        assert len(branch_node_map) == len(node_uuids)
        main_node_map = await NodeManager.get_many(
            db=db, branch=default_branch, ids=node_uuids, prefetch_relationships=True
        )
        assert len(main_node_map) == len(node_uuids)

        for node_uuid, branch_node in branch_node_map.items():
            main_node = main_node_map[node_uuid]
            for attr_name in branch_node.get_schema().attribute_names:
                branch_attr_value = getattr(branch_node, attr_name).value
                if isinstance(branch_attr_value, Enum):
                    branch_attr_value = branch_attr_value.value
                main_attr_value = getattr(main_node, attr_name).value
                if isinstance(main_attr_value, Enum):
                    main_attr_value = main_attr_value.value
                assert branch_attr_value == main_attr_value

            for rel_name in branch_node.get_schema().relationship_names:
                branch_rel_manager = getattr(branch_node, rel_name)
                main_rel_manager = getattr(main_node, rel_name)
                branch_rels = await branch_rel_manager.get_relationships(db=db)
                main_rels = await main_rel_manager.get_relationships(db=db)
                branch_peer_ids = {rel.peer_id for rel in branch_rels}
                main_peer_ids = {rel.peer_id for rel in main_rels}
                assert branch_peer_ids == main_peer_ids
