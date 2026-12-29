from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.api.schema import SchemasLoadAPI
from infrahub.core import registry
from infrahub.core.schema.cleared_fields import SchemaFieldClearsReader
from infrahub.core.schema.migrate_entry import ElementMigrateEntry, KindMigrateEntry
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.submitted_candidate import build_candidate_from_submitted_schemas
from infrahub.database.validation import verify_graph

from .shared import TestSchemaLifecycleBase

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase

INFRA_DEVICE_KIND = "InfraDevice"
LEGACY_DEVICE_KIND = "LegacyDevice"
DCIM_DEVICE_KIND = "DcimDevice"
TESTING_SITE_KIND = "TestingSite"
DEVICE_ROLE_KIND = "TestingDeviceRole"
FOO_DEVICE_ROLE_KIND = "FooDeviceRole"
TESTING_DEVICE_KIND = "TestingDevice"
HOSTNAMES = ["device-01", "device-02"]

MIGRATE_NOT_FOUND_MESSAGE = (
    "No previous name in 'migrate' was found, so the elements are created. This is expected on a new environment; "
    "on an environment that has the previous names, check the entries for a typo"
)

QUERY_DCIM_DEVICES = """
query {
  DcimDevice(order: {disable: true}) {
    edges { node { id hostname { value } } }
  }
}
"""

QUERY_DCIM_DEVICES_WITH_NOTES = """
query {
  DcimDevice(order: {disable: true}) {
    edges { node { id hostname { value } notes { value } } }
  }
}
"""

QUERY_TESTING_DEVICES = """
query {
  TestingDevice(order: {disable: true}) {
    edges { node { id name { value } function { value } } }
  }
}
"""

QUERY_LATEST_SCHEMA_CHANGE = """
query {
  InfrahubSchemaChange(limit: 1) {
    edges {
      node {
        operations(limit: 500) {
          count
          edges {
            node {
              position
              operation_type
              kind
              node_type
              section
              element_name
              property_name
              value
              previous_value
            }
          }
        }
        steps {
          edges { node { migrations { count } validations { count } } }
        }
      }
    }
  }
}
"""


def _infra_device_schema() -> dict[str, Any]:
    return {
        "version": "1.0",
        "nodes": [
            {
                "name": "Device",
                "namespace": "Infra",
                "attributes": [{"name": "name", "kind": "Text", "unique": True}],
            }
        ],
    }


def _dcim_device_schema(*, node_migrate: Any = None, hostname_migrate: Any = None) -> dict[str, Any]:
    node: dict[str, Any] = {
        "name": "Device",
        "namespace": "Dcim",
        "attributes": [{"name": "hostname", "kind": "Text", "unique": True}],
    }
    if node_migrate is not None:
        node["migrate"] = node_migrate
    if hostname_migrate is not None:
        node["attributes"][0]["migrate"] = hostname_migrate
    return {"version": "1.0", "nodes": [node]}


def _dcim_device_migrate_schema() -> dict[str, Any]:
    return _dcim_device_schema(node_migrate=[{"namespace": "Infra"}], hostname_migrate=[{"name": "name"}])


def _renamed_warning(kind: str, field: str | None, previous: str) -> dict[str, Any]:
    return {
        "type": "renamed",
        "kinds": [{"kind": kind, "field": field}],
        "message": f"Renamed from '{previous}' through 'migrate'",
    }


DCIM_RENAMED_WARNINGS = [
    _renamed_warning(kind=DCIM_DEVICE_KIND, field=None, previous=INFRA_DEVICE_KIND),
    _renamed_warning(kind=DCIM_DEVICE_KIND, field="hostname", previous="name"),
]


async def _post_schemas(client: InfrahubClient, endpoint: str, schemas: list[dict[str, Any]], branch: str) -> Any:
    return await client._post(
        url=f"{client.address}/api/schema/{endpoint}?branch={branch}", payload={"schemas": schemas}
    )


async def _load(client: InfrahubClient, schemas: list[dict[str, Any]], branch: str | None = None) -> dict[str, Any]:
    response = await _post_schemas(
        client=client, endpoint="load", schemas=schemas, branch=branch or registry.default_branch
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _create_infra_devices(client: InfrahubClient) -> list[str]:
    ids = []
    for hostname in HOSTNAMES:
        device = await client.create(kind=INFRA_DEVICE_KIND, name=hostname)
        await device.save()
        ids.append(device.id)
    return ids


async def _latest_schema_change(client: InfrahubClient, branch: str) -> dict[str, Any]:
    response = await client.execute_graphql(query=QUERY_LATEST_SCHEMA_CHANGE, branch_name=branch)
    return response["InfrahubSchemaChange"]["edges"][0]["node"]


def _operations(schema_change: dict[str, Any]) -> list[dict[str, Any]]:
    return [edge["node"] for edge in schema_change["operations"]["edges"]]


def _operations_without_migrate(schema_change: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the operations other than the ones that set `migrate`, without their position."""
    return [
        {key: value for key, value in operation.items() if key != "position"}
        for operation in _operations(schema_change)
        if operation["property_name"] != "migrate"
    ]


def _step_record_counts(schema_change: dict[str, Any]) -> list[tuple[int, int]]:
    return [
        (edge["node"]["migrations"]["count"], edge["node"]["validations"]["count"])
        for edge in schema_change["steps"]["edges"]
    ]


def _without_migrate(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _without_migrate(item) for key, item in value.items() if key != "migrate"}
    if isinstance(value, list):
        return [_without_migrate(item) for item in value]
    return value


def _stored_schema(branch: str, kind: str) -> dict[str, Any]:
    return registry.schema.get_schema_branch(name=branch).get(name=kind, duplicate=False).model_dump()


def _hash(branch: str) -> str:
    return registry.schema.get_schema_branch(name=branch).get_hash()


class TestSchemaMigrateRenameOnInstanceWithPreviousNames(TestSchemaLifecycleBase):
    @pytest.fixture(scope="class")
    async def infra_device_ids(self, client: InfrahubClient) -> list[str]:
        await _load(client=client, schemas=[_infra_device_schema()])
        return await _create_infra_devices(client=client)

    async def test_step_01_load_renames_the_node_and_the_attribute(
        self, client: InfrahubClient, infra_device_ids: list[str]
    ) -> None:
        infra_device_id = registry.schema.get(name=INFRA_DEVICE_KIND, duplicate=False).get_id()

        body = await _load(client=client, schemas=[_dcim_device_migrate_schema()])

        assert body["warnings"] == DCIM_RENAMED_WARNINGS
        assert body["schema_updated"] is True
        schema_branch = registry.schema.get_schema_branch(name=registry.default_branch)
        assert not schema_branch.has(name=INFRA_DEVICE_KIND)
        dcim_device = schema_branch.get(name=DCIM_DEVICE_KIND, duplicate=False)
        assert dcim_device.get_id() == infra_device_id
        assert dcim_device.attribute_names == ["hostname"]
        devices = await client.execute_graphql(query=QUERY_DCIM_DEVICES)
        assert sorted(
            (edge["node"]["id"], edge["node"]["hostname"]["value"]) for edge in devices["DcimDevice"]["edges"]
        ) == sorted(zip(infra_device_ids, HOSTNAMES, strict=True))

    async def test_step_02_second_load_changes_nothing(self, client: InfrahubClient) -> None:
        hash_before = _hash(branch=registry.default_branch)

        body = await _load(client=client, schemas=[_dcim_device_migrate_schema()])

        assert body["warnings"] == []
        assert body["schema_updated"] is False
        assert body["hash"] == hash_before
        assert _hash(branch=registry.default_branch) == hash_before

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)


class TestSchemaMigrateOnInstanceWithNewNames(TestSchemaLifecycleBase):
    @pytest.fixture(scope="class")
    async def dcim_device_ids(self, client: InfrahubClient) -> list[str]:
        await _load(client=client, schemas=[_dcim_device_schema()])
        ids = []
        for hostname in HOSTNAMES:
            device = await client.create(kind=DCIM_DEVICE_KIND, hostname=hostname)
            await device.save()
            ids.append(device.id)
        return ids

    async def test_step_01_first_load_changes_only_migrate(
        self, client: InfrahubClient, dcim_device_ids: list[str]
    ) -> None:
        dcim_device_id = registry.schema.get(name=DCIM_DEVICE_KIND, duplicate=False).get_id()

        body = await _load(client=client, schemas=[_dcim_device_migrate_schema()])

        assert body["warnings"] == []
        assert body["schema_updated"] is True
        assert body["diff"]["added"] == {}
        assert body["diff"]["removed"] == {}
        assert body["diff"]["changed"] == {
            DCIM_DEVICE_KIND: {
                "added": {},
                "changed": {
                    "migrate": None,
                    "attributes": {
                        "added": {},
                        "changed": {"hostname": {"added": {}, "changed": {"migrate": None}, "removed": {}}},
                        "removed": {},
                    },
                },
                "removed": {},
            }
        }
        schema_change = await _latest_schema_change(client=client, branch=registry.default_branch)
        assert [
            (operation["kind"], operation["section"], operation["element_name"], operation["property_name"])
            for operation in _operations(schema_change)
        ] == [(DCIM_DEVICE_KIND, None, None, "migrate"), (DCIM_DEVICE_KIND, "ATTRIBUTES", "hostname", "migrate")]
        dcim_device = registry.schema.get_schema_branch(name=registry.default_branch).get_node(
            name=DCIM_DEVICE_KIND, duplicate=False
        )
        assert dcim_device.get_id() == dcim_device_id
        assert dcim_device.migrate == [KindMigrateEntry(namespace="Infra")]
        assert dcim_device.get_attribute(name="hostname").migrate == [ElementMigrateEntry(name="name")]
        devices = await client.execute_graphql(query=QUERY_DCIM_DEVICES)
        assert sorted(
            (edge["node"]["id"], edge["node"]["hostname"]["value"]) for edge in devices["DcimDevice"]["edges"]
        ) == sorted(zip(dcim_device_ids, HOSTNAMES, strict=True))

    async def test_step_02_second_load_changes_nothing(self, client: InfrahubClient) -> None:
        hash_before = _hash(branch=registry.default_branch)

        body = await _load(client=client, schemas=[_dcim_device_migrate_schema()])

        assert body["warnings"] == []
        assert body["schema_updated"] is False
        assert _hash(branch=registry.default_branch) == hash_before

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)


class TestSchemaMigrateOnInstanceWithoutEitherName(TestSchemaLifecycleBase):
    @pytest.fixture(scope="class")
    async def site_loaded(self, client: InfrahubClient) -> None:
        await _load(
            client=client,
            schemas=[
                {
                    "version": "1.0",
                    "nodes": [
                        {
                            "name": "Site",
                            "namespace": "Testing",
                            "attributes": [{"name": "name", "kind": "Text", "unique": True}],
                        }
                    ],
                }
            ],
        )
        site = await client.create(kind=TESTING_SITE_KIND, name="site-01")
        await site.save()

    async def test_load_creates_the_node_and_warns_once(self, client: InfrahubClient, site_loaded: None) -> None:
        body = await _load(client=client, schemas=[_dcim_device_migrate_schema()])

        assert body["warnings"] == [
            {
                "type": "migrate_not_found",
                "kinds": [{"kind": DCIM_DEVICE_KIND, "field": None}, {"kind": DCIM_DEVICE_KIND, "field": "hostname"}],
                "message": MIGRATE_NOT_FOUND_MESSAGE,
            }
        ]
        assert list(body["diff"]["added"]) == [DCIM_DEVICE_KIND]
        schema_branch = registry.schema.get_schema_branch(name=registry.default_branch)
        assert schema_branch.has(name=DCIM_DEVICE_KIND)
        assert schema_branch.has(name=TESTING_SITE_KIND)
        assert not schema_branch.has(name=INFRA_DEVICE_KIND)
        devices = await client.execute_graphql(query=QUERY_DCIM_DEVICES)
        assert devices["DcimDevice"]["edges"] == []

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)


@dataclass(frozen=True)
class AmbiguousMatchCase:
    name: str
    branch: str
    other_schema: dict[str, Any]
    node_migrate: list[dict[str, str]]
    message: str


AMBIGUOUS_MATCH_CASES = [
    AmbiguousMatchCase(
        name="previous_and_new_kind_exist",
        branch="both-kinds",
        other_schema=_dcim_device_schema(),
        node_migrate=[{"namespace": "Infra"}],
        message=(
            f"{DCIM_DEVICE_KIND}: both '{INFRA_DEVICE_KIND}' and '{DCIM_DEVICE_KIND}' exist, "
            "remove one of them or the 'migrate' entry"
        ),
    ),
    AmbiguousMatchCase(
        name="two_previous_kinds_exist",
        branch="two-previous-kinds",
        other_schema={
            "version": "1.0",
            "nodes": [
                {
                    "name": "Device",
                    "namespace": "Legacy",
                    "attributes": [{"name": "name", "kind": "Text", "unique": True}],
                }
            ],
        },
        node_migrate=[{"namespace": "Infra"}, {"namespace": "Legacy"}],
        message=f"{DCIM_DEVICE_KIND}: 'migrate' matches both '{INFRA_DEVICE_KIND}' and '{LEGACY_DEVICE_KIND}', "
        "keep only the entry of the element to rename",
    ),
]


class TestSchemaMigrateAmbiguousMatch(TestSchemaLifecycleBase):
    @pytest.fixture(scope="class")
    async def branches_loaded(self, client: InfrahubClient) -> None:
        await _load(client=client, schemas=[_infra_device_schema()])
        await _create_infra_devices(client=client)
        for case in AMBIGUOUS_MATCH_CASES:
            await client.branch.create(branch_name=case.branch, sync_with_git=False)
            await _load(client=client, schemas=[case.other_schema], branch=case.branch)

    @pytest.mark.parametrize("endpoint", ["check", "load"])
    @pytest.mark.parametrize("case", AMBIGUOUS_MATCH_CASES, ids=lambda case: case.name)
    async def test_load_is_refused(
        self, client: InfrahubClient, branches_loaded: None, case: AmbiguousMatchCase, endpoint: str
    ) -> None:
        hash_before = _hash(branch=case.branch)
        schema = _dcim_device_schema(node_migrate=case.node_migrate, hostname_migrate=[{"name": "name"}])

        response = await _post_schemas(client=client, endpoint=endpoint, schemas=[schema], branch=case.branch)

        assert response.status_code == 422
        assert response.json() == {
            "data": None,
            "errors": [{"message": case.message, "extensions": {"code": 422}}],
        }
        assert _hash(branch=case.branch) == hash_before

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)


MIGRATE_BRANCH = "rename-by-migrate"
ID_BRANCH = "rename-by-id"


class TestSchemaMigrateEquivalentToRenameById(TestSchemaLifecycleBase):
    @pytest.fixture(scope="class")
    async def branches_with_data(self, client: InfrahubClient) -> None:
        schema = _infra_device_schema()
        schema["nodes"][0]["attributes"].append({"name": "description", "kind": "Text", "optional": True})
        await _load(client=client, schemas=[schema])
        for hostname in HOSTNAMES:
            device = await client.create(kind=INFRA_DEVICE_KIND, name=hostname, description=f"{hostname} notes")
            await device.save()
        for branch in (MIGRATE_BRANCH, ID_BRANCH):
            await client.branch.create(branch_name=branch, sync_with_git=False)

    @staticmethod
    def _renamed_schema() -> dict[str, Any]:
        """The renamed file, where the renamed optional attribute has no `optional` key."""
        return {
            "version": "1.0",
            "nodes": [
                {
                    "name": "Device",
                    "namespace": "Dcim",
                    "attributes": [
                        {"name": "hostname", "kind": "Text", "unique": True},
                        {"name": "notes", "kind": "Text"},
                    ],
                }
            ],
        }

    async def test_step_01_rename_by_migrate_and_by_id(self, client: InfrahubClient, branches_with_data: None) -> None:
        infra_device = registry.schema.get(name=INFRA_DEVICE_KIND, branch=ID_BRANCH, duplicate=False)
        by_id = self._renamed_schema()
        by_id["nodes"][0]["id"] = infra_device.get_id()
        by_id["nodes"][0]["attributes"][0]["id"] = infra_device.get_attribute(name="name").id
        by_id["nodes"][0]["attributes"][1]["id"] = infra_device.get_attribute(name="description").id
        by_migrate = self._renamed_schema()
        by_migrate["nodes"][0]["migrate"] = [{"namespace": "Infra"}]
        by_migrate["nodes"][0]["attributes"][0]["migrate"] = [{"name": "name"}]
        by_migrate["nodes"][0]["attributes"][1]["migrate"] = [{"name": "description"}]

        migrate_body = await _load(client=client, schemas=[by_migrate], branch=MIGRATE_BRANCH)
        id_body = await _load(client=client, schemas=[by_id], branch=ID_BRANCH)

        assert migrate_body["warnings"] == [
            *DCIM_RENAMED_WARNINGS,
            _renamed_warning(kind=DCIM_DEVICE_KIND, field="notes", previous="description"),
        ]
        assert id_body["warnings"] == []
        assert _without_migrate(migrate_body["diff"]) == id_body["diff"]

    async def test_step_02_stored_schemas_are_equal_except_migrate(self) -> None:
        by_migrate = _stored_schema(branch=MIGRATE_BRANCH, kind=DCIM_DEVICE_KIND)
        by_id = _stored_schema(branch=ID_BRANCH, kind=DCIM_DEVICE_KIND)

        assert _without_migrate(by_migrate) == _without_migrate(by_id)
        assert by_id["migrate"] is None
        assert by_migrate["migrate"] == [{"name": None, "namespace": "Infra"}]
        for branch in (MIGRATE_BRANCH, ID_BRANCH):
            dcim_device = registry.schema.get(name=DCIM_DEVICE_KIND, branch=branch, duplicate=False)
            assert dcim_device.get_attribute(name="notes").optional is True
            assert not registry.schema.get_schema_branch(name=branch).has(name=INFRA_DEVICE_KIND)

    async def test_step_03_data_is_equal(self, client: InfrahubClient) -> None:
        by_migrate = await client.execute_graphql(query=QUERY_DCIM_DEVICES_WITH_NOTES, branch_name=MIGRATE_BRANCH)
        by_id = await client.execute_graphql(query=QUERY_DCIM_DEVICES_WITH_NOTES, branch_name=ID_BRANCH)

        assert by_migrate == by_id
        assert sorted(
            (edge["node"]["hostname"]["value"], edge["node"]["notes"]["value"])
            for edge in by_migrate["DcimDevice"]["edges"]
        ) == [("device-01", "device-01 notes"), ("device-02", "device-02 notes")]

    async def test_step_04_recorded_operations_are_equal_except_migrate(self, client: InfrahubClient) -> None:
        by_migrate = await _latest_schema_change(client=client, branch=MIGRATE_BRANCH)
        by_id = await _latest_schema_change(client=client, branch=ID_BRANCH)

        assert _operations_without_migrate(by_migrate) == _operations_without_migrate(by_id)
        assert [
            (operation["section"], operation["element_name"])
            for operation in _operations(by_migrate)
            if operation["property_name"] == "migrate"
        ] == [(None, None), ("ATTRIBUTES", "description"), ("ATTRIBUTES", "name")]
        assert [operation for operation in _operations(by_id) if operation["property_name"] == "migrate"] == []

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)


GENERIC_MIGRATE_BRANCH = "generic-by-migrate"
GENERIC_ID_BRANCH = "generic-by-id"


def _device_role_schema(namespace: str, attribute: str) -> dict[str, Any]:
    return {
        "version": "1.0",
        "generics": [
            {
                "name": "DeviceRole",
                "namespace": namespace,
                "attributes": [{"name": attribute, "kind": "Text", "unique": True}],
            }
        ],
        "nodes": [
            {
                "name": "Device",
                "namespace": "Testing",
                "inherit_from": [f"{namespace}DeviceRole"],
                "attributes": [{"name": "name", "kind": "Text", "unique": True}],
            }
        ],
    }


class TestSchemaMigrateGenericRename(TestSchemaLifecycleBase):
    @pytest.fixture(scope="class")
    async def branches_with_data(self, client: InfrahubClient) -> list[str]:
        await _load(client=client, schemas=[_device_role_schema(namespace="Testing", attribute="role")])
        ids = []
        for name, role in (("device-01", "edge"), ("device-02", "core")):
            device = await client.create(kind=TESTING_DEVICE_KIND, name=name, role=role)
            await device.save()
            ids.append(device.id)
        for branch in (GENERIC_MIGRATE_BRANCH, GENERIC_ID_BRANCH):
            await client.branch.create(branch_name=branch, sync_with_git=False)
        return ids

    async def test_step_01_rename_the_generic_by_migrate_and_by_id(
        self, client: InfrahubClient, branches_with_data: list[str]
    ) -> None:
        role = registry.schema.get(name=DEVICE_ROLE_KIND, branch=GENERIC_ID_BRANCH, duplicate=False)
        by_id = _device_role_schema(namespace="Foo", attribute="role")
        by_id["generics"][0]["id"] = role.get_id()
        by_migrate = _device_role_schema(namespace="Foo", attribute="role")
        by_migrate["generics"][0]["migrate"] = [{"namespace": "Testing"}]

        migrate_body = await _load(client=client, schemas=[by_migrate], branch=GENERIC_MIGRATE_BRANCH)
        id_body = await _load(client=client, schemas=[by_id], branch=GENERIC_ID_BRANCH)

        assert migrate_body["warnings"] == [
            _renamed_warning(kind=FOO_DEVICE_ROLE_KIND, field=None, previous=DEVICE_ROLE_KIND)
        ]
        assert id_body["warnings"] == []
        by_migrate_change = await _latest_schema_change(client=client, branch=GENERIC_MIGRATE_BRANCH)
        by_id_change = await _latest_schema_change(client=client, branch=GENERIC_ID_BRANCH)
        assert _operations_without_migrate(by_migrate_change) == _operations_without_migrate(by_id_change)

    async def test_step_02_rename_an_attribute_of_the_generic_by_migrate_and_by_id(
        self, client: InfrahubClient
    ) -> None:
        role = registry.schema.get(name=FOO_DEVICE_ROLE_KIND, branch=GENERIC_ID_BRANCH, duplicate=False)
        by_id = _device_role_schema(namespace="Foo", attribute="function")
        by_id["generics"][0]["attributes"][0]["id"] = role.get_attribute(name="role").id
        by_migrate = _device_role_schema(namespace="Foo", attribute="function")
        by_migrate["generics"][0]["migrate"] = [{"namespace": "Testing"}]
        by_migrate["generics"][0]["attributes"][0]["migrate"] = [{"name": "role"}]

        migrate_body = await _load(client=client, schemas=[by_migrate], branch=GENERIC_MIGRATE_BRANCH)
        id_body = await _load(client=client, schemas=[by_id], branch=GENERIC_ID_BRANCH)

        assert migrate_body["warnings"] == [
            _renamed_warning(kind=FOO_DEVICE_ROLE_KIND, field="function", previous="role")
        ]
        assert id_body["warnings"] == []
        by_migrate_change = await _latest_schema_change(client=client, branch=GENERIC_MIGRATE_BRANCH)
        by_id_change = await _latest_schema_change(client=client, branch=GENERIC_ID_BRANCH)
        assert _operations_without_migrate(by_migrate_change) == _operations_without_migrate(by_id_change)

    async def test_step_03_stored_schemas_are_equal_except_migrate(self) -> None:
        for kind in (FOO_DEVICE_ROLE_KIND, TESTING_DEVICE_KIND):
            assert _without_migrate(_stored_schema(branch=GENERIC_MIGRATE_BRANCH, kind=kind)) == _without_migrate(
                _stored_schema(branch=GENERIC_ID_BRANCH, kind=kind)
            )
        for branch in (GENERIC_MIGRATE_BRANCH, GENERIC_ID_BRANCH):
            schema_branch = registry.schema.get_schema_branch(name=branch)
            assert not schema_branch.has(name=DEVICE_ROLE_KIND)
            device = schema_branch.get_node(name=TESTING_DEVICE_KIND, duplicate=False)
            assert device.inherit_from == [FOO_DEVICE_ROLE_KIND]
            assert sorted(device.attribute_names) == ["function", "name"]

    async def test_step_04_inheriting_nodes_keep_their_data(
        self, client: InfrahubClient, branches_with_data: list[str]
    ) -> None:
        by_migrate = await client.execute_graphql(query=QUERY_TESTING_DEVICES, branch_name=GENERIC_MIGRATE_BRANCH)
        by_id = await client.execute_graphql(query=QUERY_TESTING_DEVICES, branch_name=GENERIC_ID_BRANCH)

        assert by_migrate == by_id
        assert sorted(
            (edge["node"]["id"], edge["node"]["name"]["value"], edge["node"]["function"]["value"])
            for edge in by_migrate["TestingDevice"]["edges"]
        ) == sorted(zip(branches_with_data, ["device-01", "device-02"], ["edge", "core"], strict=True))

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)


QUERY_TESTING_DEVICE_TITLES = """
query {
  TestingDevice(order: {disable: true}) {
    edges { node { id title { value } } }
  }
}
"""


def _overridden_label_schema(attribute: str, migrate: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """A generic attribute that the node overrides with its own definition of the same name."""
    generic_attribute: dict[str, Any] = {"name": attribute, "kind": "Text", "optional": True}
    node_attribute: dict[str, Any] = {
        "name": attribute,
        "kind": "Text",
        "optional": True,
        "description": "Set on the device",
    }
    if migrate is not None:
        generic_attribute["migrate"] = migrate
        node_attribute["migrate"] = migrate
    return {
        "version": "1.0",
        "generics": [{"name": "DeviceRole", "namespace": "Testing", "attributes": [generic_attribute]}],
        "nodes": [
            {
                "name": "Device",
                "namespace": "Testing",
                "inherit_from": [DEVICE_ROLE_KIND],
                "attributes": [{"name": "name", "kind": "Text", "unique": True}, node_attribute],
            }
        ],
    }


class TestSchemaMigrateOverriddenField(TestSchemaLifecycleBase):
    @pytest.fixture(scope="class")
    async def devices(self, client: InfrahubClient) -> list[str]:
        await _load(client=client, schemas=[_overridden_label_schema(attribute="label")])
        device = registry.schema.get_node_schema(name=TESTING_DEVICE_KIND, duplicate=False)
        assert not device.get_attribute(name="label").inherited
        ids = []
        for name, label in (("device-01", "edge"), ("device-02", "core")):
            created = await client.create(kind=TESTING_DEVICE_KIND, name=name, label=label)
            await created.save()
            ids.append(created.id)
        return ids

    async def test_step_01_rename_the_generic_field_and_the_override_together(
        self, client: InfrahubClient, devices: list[str]
    ) -> None:
        body = await _load(
            client=client, schemas=[_overridden_label_schema(attribute="title", migrate=[{"name": "label"}])]
        )

        assert sorted(body["warnings"], key=lambda warning: warning["kinds"][0]["kind"]) == [
            _renamed_warning(kind=TESTING_DEVICE_KIND, field="title", previous="label"),
            _renamed_warning(kind=DEVICE_ROLE_KIND, field="title", previous="label"),
        ]
        device = registry.schema.get_node_schema(name=TESTING_DEVICE_KIND, duplicate=False)
        assert "label" not in device.attribute_names
        assert not device.get_attribute(name="title").inherited

    async def test_step_02_the_override_keeps_its_data(self, client: InfrahubClient, devices: list[str]) -> None:
        response = await client.execute_graphql(query=QUERY_TESTING_DEVICE_TITLES)

        assert sorted(
            (edge["node"]["id"], edge["node"]["title"]["value"]) for edge in response["TestingDevice"]["edges"]
        ) == sorted(zip(devices, ["edge", "core"], strict=True))

    @pytest.mark.parametrize("endpoint", ["check", "load"])
    async def test_step_03_an_entry_naming_an_inherited_field_is_refused(
        self, client: InfrahubClient, devices: list[str], endpoint: str
    ) -> None:
        schema = _overridden_label_schema(attribute="title")
        schema["generics"][0]["attributes"].append({"name": "role", "kind": "Text", "optional": True})
        await _load(client=client, schemas=[schema])
        hash_before = _hash(branch=registry.default_branch)
        schema["nodes"][0]["attributes"].append(
            {"name": "function", "kind": "Text", "optional": True, "migrate": [{"name": "role"}]}
        )

        response = await _post_schemas(
            client=client, endpoint=endpoint, schemas=[schema], branch=registry.default_branch
        )

        assert response.status_code == 422
        assert response.json() == {
            "data": None,
            "errors": [
                {
                    "message": f"{TESTING_DEVICE_KIND}.function: 'role' is inherited from '{DEVICE_ROLE_KIND}', "
                    "and 'migrate' cannot move a field from a generic to a node, remove the entry",
                    "extensions": {"code": 422},
                }
            ],
        }
        assert _hash(branch=registry.default_branch) == hash_before

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)


ORDER_MIGRATE_FIRST_BRANCH = "migrate-file-first"
ORDER_MIGRATE_LAST_BRANCH = "migrate-file-last"


def _dcim_device_serial_schema() -> dict[str, Any]:
    """The same kind as the file with the entries, with a second attribute and no `migrate` key."""
    return {
        "version": "1.0",
        "nodes": [
            {
                "name": "Device",
                "namespace": "Dcim",
                "attributes": [
                    {"name": "hostname", "kind": "Text", "unique": True},
                    {"name": "serial", "kind": "Text", "optional": True},
                ],
            }
        ],
    }


def _without_serial_id(schema: dict[str, Any]) -> dict[str, Any]:
    """Return the schema without the `id` of the attribute that each branch creates on its own."""
    return {
        **schema,
        "attributes": [
            {key: value for key, value in attribute.items() if key != "id" or attribute["name"] != "serial"}
            for attribute in schema["attributes"]
        ],
    }


class TestSchemaMigrateKindInSeveralFiles(TestSchemaLifecycleBase):
    @pytest.fixture(scope="class")
    async def branches_with_data(self, client: InfrahubClient) -> list[str]:
        await _load(client=client, schemas=[_infra_device_schema()])
        ids = await _create_infra_devices(client=client)
        for branch in (ORDER_MIGRATE_FIRST_BRANCH, ORDER_MIGRATE_LAST_BRANCH):
            await client.branch.create(branch_name=branch, sync_with_git=False)
        return ids

    async def test_step_01_both_file_orders_give_the_same_result(
        self, client: InfrahubClient, branches_with_data: list[str]
    ) -> None:
        first_body = await _load(
            client=client,
            schemas=[_dcim_device_migrate_schema(), _dcim_device_serial_schema()],
            branch=ORDER_MIGRATE_FIRST_BRANCH,
        )
        last_body = await _load(
            client=client,
            schemas=[_dcim_device_serial_schema(), _dcim_device_migrate_schema()],
            branch=ORDER_MIGRATE_LAST_BRANCH,
        )

        assert first_body["warnings"] == DCIM_RENAMED_WARNINGS
        assert last_body["warnings"] == DCIM_RENAMED_WARNINGS
        first_schema = _stored_schema(branch=ORDER_MIGRATE_FIRST_BRANCH, kind=DCIM_DEVICE_KIND)
        last_schema = _stored_schema(branch=ORDER_MIGRATE_LAST_BRANCH, kind=DCIM_DEVICE_KIND)
        assert _without_serial_id(first_schema) == _without_serial_id(last_schema)
        assert first_schema["migrate"] == [{"name": None, "namespace": "Infra"}]
        assert first_schema["id"] == registry.schema.get(name=INFRA_DEVICE_KIND, duplicate=False).get_id()
        assert sorted(attribute["name"] for attribute in first_schema["attributes"]) == ["hostname", "serial"]
        first_devices = await client.execute_graphql(query=QUERY_DCIM_DEVICES, branch_name=ORDER_MIGRATE_FIRST_BRANCH)
        last_devices = await client.execute_graphql(query=QUERY_DCIM_DEVICES, branch_name=ORDER_MIGRATE_LAST_BRANCH)
        assert first_devices == last_devices
        assert sorted(
            (edge["node"]["id"], edge["node"]["hostname"]["value"]) for edge in first_devices["DcimDevice"]["edges"]
        ) == sorted(zip(branches_with_data, HOSTNAMES, strict=True))

    async def test_step_02_a_load_that_changes_only_migrate_runs_no_migration_and_no_check(
        self, db: InfrahubDatabase, client: InfrahubClient
    ) -> None:
        schemas = [
            _dcim_device_schema(node_migrate=[{"namespace": "Infra"}, {"namespace": "Legacy"}], hostname_migrate=[]),
            _dcim_device_serial_schema(),
        ]
        load_api = SchemasLoadAPI.model_validate({"schemas": schemas})
        clears_reader = SchemaFieldClearsReader()
        file_clears = clears_reader.read_files(payloads=[schema.payload for schema in load_api.schemas])
        submitted = await build_candidate_from_submitted_schemas(
            db=db,
            candidate_builder=build_schema_candidate_builder(),
            branch_schema=registry.schema.get_schema_branch(name=ORDER_MIGRATE_FIRST_BRANCH),
            default_branch_schema=registry.schema.get_schema_branch(name=registry.default_branch),
            schemas=[schema.internal_schema for schema in load_api.schemas],
            clears=clears_reader.combine(file_clears=file_clears),
            file_clears=file_clears,
        )

        assert submitted.candidate.validation.constraints == []
        assert submitted.candidate.validation.migrations == []

        body = await _load(client=client, schemas=schemas, branch=ORDER_MIGRATE_FIRST_BRANCH)

        assert body["warnings"] == []
        assert body["schema_updated"] is True
        schema_change = await _latest_schema_change(client=client, branch=ORDER_MIGRATE_FIRST_BRANCH)
        assert [
            (operation["section"], operation["element_name"], operation["property_name"])
            for operation in _operations(schema_change)
        ] == [(None, None, "migrate"), ("ATTRIBUTES", "hostname", "migrate")]
        assert _step_record_counts(schema_change) == [(0, 0)]
        dcim_device = registry.schema.get_schema_branch(name=ORDER_MIGRATE_FIRST_BRANCH).get_node(
            name=DCIM_DEVICE_KIND, duplicate=False
        )
        assert sorted(dcim_device.migrate or []) == [
            KindMigrateEntry(namespace="Infra"),
            KindMigrateEntry(namespace="Legacy"),
        ]
        assert dcim_device.get_attribute(name="hostname").migrate is None

    async def test_final_validate(self, db: InfrahubDatabase) -> None:
        await verify_graph(db=db)
