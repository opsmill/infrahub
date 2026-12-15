from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.factory import build_schema_change_impact_repository
from infrahub.database.validation import verify_graph
from tests.helpers.schema_load import schema_file
from tests.helpers.test_app import TestInfrahubAppHoldingWorkflows

from .shared import (
    CARD_KIND,
    HEIGHT_ATTRIBUTE,
    RACK_KIND,
    SERIAL_ATTRIBUTE,
    SERIAL_LABEL,
    SchemaChangeDataset,
    TestSchemaChangeBase,
    kind_with,
    load_kinds,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    import httpx
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from tests.adapters.workflow import HoldingWorkflowExecution
    from tests.helpers.test_client import InfrahubTestClient

SERIAL_BRANCH = "add-serial"
NBR_CARDS = 12
NBR_CARDS_CHANGED_ON_BRANCH = 4

ASSET_TAG_ATTRIBUTE = "asset_tag"
VERIFIED_KINDS = [CARD_KIND, RACK_KIND, *INTERNAL_SCHEMA_NODE_KINDS]

SERIAL = {"name": SERIAL_ATTRIBUTE, "kind": "Text", "optional": True}
ASSET_TAG = {"name": ASSET_TAG_ATTRIBUTE, "kind": "Text", "optional": True}
HEIGHT = {"name": HEIGHT_ATTRIBUTE, "kind": "Number", "optional": True}

CARD_WITH_SERIAL = kind_with("Card", SERIAL)
CARD_WITH_MANDATORY_SERIAL_AND_ASSET_TAG = kind_with("Card", {**SERIAL, "optional": False}, ASSET_TAG)
CARD_WITH_SERIAL_LABEL = kind_with("Card", {**SERIAL, "label": SERIAL_LABEL})
CARD_WITH_ASSET_TAG = kind_with("Card", ASSET_TAG)
RACK_WITH_HEIGHT = kind_with("Rack", HEIGHT)


def asset_tag_definition(order_weight: int) -> dict[str, Any]:
    """Return the attribute `asset_tag` as a schema file that leaves its other properties out defines it."""
    return {
        "state": "present",
        "name": ASSET_TAG_ATTRIBUTE,
        "kind": "Text",
        "read_only": False,
        "unique": False,
        "optional": True,
        "ordered": True,
        "allow_override": "any",
        "display": "default",
        "order_weight": order_weight,
    }


STAGED_QUERY = """
query {
  InfrahubSchemaChange(status: [STAGED]) {
    count
    edges {
      node {
        id
        status
        version
        expected_version
        operations {
          edges { node { position operation_type kind element_name property_name value previous_value } }
        }
        impact {
          id
          status
          error
          out_of_date
          invalid_operations { position reason current_value }
          schema_error
          data_changed
          steps {
            edges {
              node {
                status
                migrations {
                  edges { node { migration_name path status kind_counts { kind node_count deleted_count } } }
                }
                validations {
                  edges {
                    node {
                      constraint_name
                      path
                      result
                      failing_nodes(limit: 100) { total count hidden_count edges { node { id } } }
                    }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
"""

CALCULATE = """
mutation {
  SchemaChangeStagedImpactCalculate { ok task { id } }
}
"""


def operation(
    *,
    position: int,
    operation_type: str,
    element_name: str,
    property_name: str | None = None,
    value: Any = None,
    previous_value: Any = None,
) -> dict[str, Any]:
    """Return an operation on a field of the card as the staged schema change lists it."""
    return {
        "node": {
            "position": position,
            "operation_type": operation_type,
            "kind": CARD_KIND,
            "element_name": element_name,
            "property_name": property_name,
            "value": value,
            "previous_value": previous_value,
        }
    }


def validation(*, constraint_name: str, path: str, failing_node_ids: list[str] | None = None) -> dict[str, Any]:
    """Return a validation as the step of an impact lists it for a viewer of every kind, failed when given nodes."""
    node_ids = failing_node_ids or []
    return {
        "node": {
            "constraint_name": constraint_name,
            "path": path,
            "result": "FAILED" if node_ids else "PASSED",
            "failing_nodes": {
                "total": len(node_ids),
                "count": len(node_ids),
                "hidden_count": 0,
                "edges": [{"node": {"id": node_id}} for node_id in node_ids],
            },
        }
    }


def impact_without_step(*, invalid_operations: list[dict[str, Any]]) -> dict[str, Any]:
    """Return the fields of an impact, but its ID, that was calculated for operations that no longer fit."""
    return {
        "status": "DONE",
        "error": None,
        "out_of_date": False,
        "invalid_operations": invalid_operations,
        "schema_error": None,
        "data_changed": False,
        "steps": {"edges": []},
    }


async def stage(
    *,
    test_client: InfrahubTestClient,
    token: str,
    branch_name: str,
    nodes: list[dict[str, Any]],
    generics: Sequence[dict[str, Any]] = (),
) -> httpx.Response:
    """Stage one schema file that holds these definitions on a branch."""
    return await test_client.post(
        f"/api/schema/stage?branch={branch_name}",
        json={"schemas": [schema_file(*nodes, generics=generics)]},
        headers={"X-INFRAHUB-KEY": token},
    )


async def read_staged(*, client: InfrahubClient, branch_name: str) -> list[dict[str, Any]]:
    """Return every staged schema change that the query lists on a branch, with its impact."""
    result = await client.execute_graphql(query=STAGED_QUERY, branch_name=branch_name)
    listed = result["InfrahubSchemaChange"]
    assert listed["count"] == len(listed["edges"])
    return [edge["node"] for edge in listed["edges"]]


async def read_one_staged(*, client: InfrahubClient, branch_name: str) -> dict[str, Any]:
    [staged] = await read_staged(client=client, branch_name=branch_name)
    return staged


async def recalculate(*, client: InfrahubClient, branch_name: str) -> None:
    result = await client.execute_graphql(query=CALCULATE, branch_name=branch_name)
    assert result["SchemaChangeStagedImpactCalculate"]["ok"] is True
    assert result["SchemaChangeStagedImpactCalculate"]["task"]["id"]


async def create_cards(*, client: InfrahubClient, names: list[str], branch_name: str) -> list[str]:
    """Create one card for each name on a branch in one request, and return their IDs in the order of the names."""
    creations = "\n".join(
        f'card_{index}: {CARD_KIND}Create(data: {{name: {{value: "{name}"}}}}) {{ object {{ id }} }}'
        for index, name in enumerate(names)
    )
    result = await client.execute_graphql(query=f"mutation {{ {creations} }}", branch_name=branch_name)
    return [result[f"card_{index}"]["object"]["id"] for index in range(len(names))]


async def set_serials(*, client: InfrahubClient, card_ids: list[str], branch_name: str, prefix: str = "SN") -> None:
    """Give each of these cards a serial that starts with the prefix on a branch, in one request."""
    updates = "\n".join(
        f'card_{index}: {CARD_KIND}Update(data: {{id: "{card_id}", {SERIAL_ATTRIBUTE}: {{value: "{prefix}-{index}"}}}}) '
        "{ ok }"
        for index, card_id in enumerate(card_ids)
    )
    result = await client.execute_graphql(query=f"mutation {{ {updates} }}", branch_name=branch_name)
    assert all(update["ok"] for update in result.values())


class TestStagedSchemaChange(TestInfrahubAppHoldingWorkflows, TestSchemaChangeBase):
    """Stages schema changes on branches of a schema whose card has an optional serial, with twelve cards without one.

    The tests run in the order of the file: each test of the branch `add-serial` reads what the tests before it left.
    """

    @pytest.fixture(scope="class")
    async def card_ids(self, client: InfrahubClient, schema_change_dataset: SchemaChangeDataset) -> list[str]:
        """The cards of the default branch, none with a serial, in the order of their IDs."""
        await load_kinds(client, CARD_WITH_SERIAL, branch_name=registry.default_branch)
        created = await create_cards(
            client=client,
            names=[f"card-{index}" for index in range(NBR_CARDS - len(schema_change_dataset.card_ids))],
            branch_name=registry.default_branch,
        )
        return sorted([*schema_change_dataset.card_ids, *created])

    @pytest.fixture(scope="class")
    async def staged_serial(
        self, client: InfrahubClient, test_client: InfrahubTestClient, api_admin_token: str, card_ids: list[str]
    ) -> str:
        """Stage a mandatory serial and a new attribute of the card on a new branch, and return its ID."""
        await client.branch.create(branch_name=SERIAL_BRANCH)

        response = await stage(
            test_client=test_client,
            token=api_admin_token,
            branch_name=SERIAL_BRANCH,
            nodes=[CARD_WITH_MANDATORY_SERIAL_AND_ASSET_TAG],
        )

        assert response.status_code == 202
        return response.json()["schema_change_id"]

    async def test_staged_change_lists_its_operations_migration_counts_and_every_validation_with_its_failing_nodes(
        self, client: InfrahubClient, staged_serial: str, card_ids: list[str]
    ) -> None:
        staged = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)

        impact_id = staged["impact"].pop("id")
        assert impact_id
        assert staged == {
            "id": staged_serial,
            "status": "STAGED",
            "version": None,
            "expected_version": 3,
            "operations": {
                "edges": [
                    operation(
                        position=0,
                        operation_type="ELEMENT_PROPERTY",
                        element_name=SERIAL_ATTRIBUTE,
                        property_name="optional",
                        value=False,
                        previous_value=True,
                    ),
                    operation(
                        position=1,
                        operation_type="ELEMENT_ADD",
                        element_name=ASSET_TAG_ATTRIBUTE,
                        value=asset_tag_definition(order_weight=2000),
                    ),
                ]
            },
            "impact": {
                "status": "DONE",
                "error": None,
                "out_of_date": False,
                "invalid_operations": [],
                "schema_error": None,
                "data_changed": False,
                "steps": {
                    "edges": [
                        {
                            "node": {
                                "status": "WOULD_FAIL",
                                "migrations": {
                                    "edges": [
                                        {
                                            "node": {
                                                "migration_name": "node.attribute.add",
                                                "path": f"schema/{CARD_KIND}/{ASSET_TAG_ATTRIBUTE}",
                                                "status": "PLANNED",
                                                "kind_counts": [
                                                    {"kind": CARD_KIND, "node_count": NBR_CARDS, "deleted_count": 0}
                                                ],
                                            }
                                        },
                                        {
                                            "node": {
                                                "migration_name": "attribute.optional.update",
                                                "path": f"schema/{CARD_KIND}/{SERIAL_ATTRIBUTE}/optional",
                                                "status": "PLANNED",
                                                "kind_counts": [],
                                            }
                                        },
                                    ]
                                },
                                "validations": {
                                    "edges": [
                                        validation(
                                            constraint_name="node.attribute.add",
                                            path=f"schema/{CARD_KIND}/{ASSET_TAG_ATTRIBUTE}",
                                        ),
                                        validation(
                                            constraint_name="attribute.optional.update",
                                            path=f"schema/{CARD_KIND}/{SERIAL_ATTRIBUTE}/optional",
                                            failing_node_ids=card_ids,
                                        ),
                                    ]
                                },
                            }
                        }
                    ]
                },
            },
        }

    async def test_impact_reads_the_cards_changed_on_its_branch_only_and_stays_up_to_date(
        self, client: InfrahubClient, staged_serial: str, card_ids: list[str]
    ) -> None:
        await set_serials(client=client, card_ids=card_ids, branch_name=registry.default_branch)
        after_the_default_branch = (await read_one_staged(client=client, branch_name=SERIAL_BRANCH))["impact"]
        await set_serials(client=client, card_ids=card_ids[:NBR_CARDS_CHANGED_ON_BRANCH], branch_name=SERIAL_BRANCH)

        impact = (await read_one_staged(client=client, branch_name=SERIAL_BRANCH))["impact"]

        assert (after_the_default_branch["data_changed"], impact["data_changed"]) == (False, True)
        assert impact["out_of_date"] is False

    async def test_schema_load_on_the_branch_sets_the_impact_out_of_date(
        self, db: InfrahubDatabase, client: InfrahubClient, staged_serial: str
    ) -> None:
        await load_kinds(client, RACK_WITH_HEIGHT, branch_name=SERIAL_BRANCH)
        await verify_graph(db=db, kinds=VERIFIED_KINDS)

        staged = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)

        assert staged["id"] == staged_serial
        assert staged["impact"]["out_of_date"] is True

    async def test_staging_another_file_replaces_the_staged_change_and_its_impact(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        staged_serial: str,
    ) -> None:
        replaced = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)

        response = await stage(
            test_client=test_client, token=api_admin_token, branch_name=SERIAL_BRANCH, nodes=[CARD_WITH_SERIAL_LABEL]
        )

        assert response.status_code == 202
        schema_change_id = response.json()["schema_change_id"]
        assert schema_change_id not in {None, staged_serial}
        staged = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)
        impact_id = staged["impact"].pop("id")
        assert impact_id != replaced["impact"]["id"]
        assert staged == {
            "id": schema_change_id,
            "status": "STAGED",
            "version": None,
            "expected_version": 4,
            "operations": {
                "edges": [
                    operation(
                        position=0,
                        operation_type="ELEMENT_PROPERTY",
                        element_name=SERIAL_ATTRIBUTE,
                        property_name="label",
                        value=SERIAL_LABEL,
                        previous_value="Serial",
                    )
                ]
            },
            "impact": {
                "status": "DONE",
                "error": None,
                "out_of_date": False,
                "invalid_operations": [],
                "schema_error": None,
                "data_changed": False,
                "steps": {
                    "edges": [
                        {
                            "node": {
                                "status": "PASSES",
                                "migrations": {"edges": []},
                                "validations": {"edges": []},
                            }
                        }
                    ]
                },
            },
        }
        assert await build_schema_change_impact_repository(db=db).get_impact(impact_id=replaced["impact"]["id"]) is None

    async def test_staging_while_a_recalculation_runs_stores_the_impact_of_the_new_change_only(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        workflow_local: HoldingWorkflowExecution,
        staged_serial: str,
    ) -> None:
        with workflow_local.hold() as held:
            await recalculate(client=client, branch_name=SERIAL_BRANCH)
            recalculated_impact_id = (await read_one_staged(client=client, branch_name=SERIAL_BRANCH))["impact"]["id"]
            response = await stage(
                test_client=test_client, token=api_admin_token, branch_name=SERIAL_BRANCH, nodes=[CARD_WITH_ASSET_TAG]
            )
        assert response.status_code == 202
        recalculation, calculation = held

        await workflow_local.run(recalculation)

        staged = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)
        assert staged["id"] == response.json()["schema_change_id"]
        assert staged["impact"]["id"] != recalculated_impact_id
        assert staged["impact"]["status"] == "RUNNING"
        assert staged["impact"]["steps"] == {"edges": []}
        impacts = build_schema_change_impact_repository(db=db)
        assert await impacts.get_impact(impact_id=recalculated_impact_id) is None

        await workflow_local.run(calculation)

        calculated = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)
        assert calculated["id"] == staged["id"]
        assert calculated["impact"]["id"] == staged["impact"]["id"]
        assert calculated["impact"]["status"] == "DONE"
        assert [
            (migration["node"]["migration_name"], migration["node"]["path"])
            for step in calculated["impact"]["steps"]["edges"]
            for migration in step["node"]["migrations"]["edges"]
        ] == [("node.attribute.add", f"schema/{CARD_KIND}/{ASSET_TAG_ATTRIBUTE}")]
        assert await impacts.get_impact(impact_id=recalculated_impact_id) is None

    async def test_rebase_of_the_branch_sets_the_impact_out_of_date(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        card_ids: list[str],
    ) -> None:
        branch_name = "rebased-with-a-staged-change"
        await client.branch.create(branch_name=branch_name)
        response = await stage(
            test_client=test_client, token=api_admin_token, branch_name=branch_name, nodes=[CARD_WITH_ASSET_TAG]
        )
        assert response.status_code == 202
        assert (await read_one_staged(client=client, branch_name=branch_name))["impact"]["out_of_date"] is False

        assert await client.branch.rebase(branch_name=branch_name)
        await verify_graph(db=db, kinds=VERIFIED_KINDS)

        staged = await read_one_staged(client=client, branch_name=branch_name)
        assert staged["id"] == response.json()["schema_change_id"]
        assert staged["impact"]["out_of_date"] is True

    async def test_impact_names_the_operation_whose_previous_value_the_branch_no_longer_holds(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        card_ids: list[str],
    ) -> None:
        branch_name = "label-changed-after-staging"
        await client.branch.create(branch_name=branch_name)
        response = await stage(
            test_client=test_client, token=api_admin_token, branch_name=branch_name, nodes=[CARD_WITH_SERIAL_LABEL]
        )
        assert response.status_code == 202
        await load_kinds(client, kind_with("Card", {**SERIAL, "label": "S/N"}), branch_name=branch_name)
        await verify_graph(db=db, kinds=VERIFIED_KINDS)

        await recalculate(client=client, branch_name=branch_name)

        staged = await read_one_staged(client=client, branch_name=branch_name)
        del staged["impact"]["id"]
        assert staged["impact"] == impact_without_step(
            invalid_operations=[{"position": 0, "reason": "VALUE_CHANGED", "current_value": "S/N"}]
        )
