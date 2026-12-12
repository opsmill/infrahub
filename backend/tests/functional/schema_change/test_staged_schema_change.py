from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.uuidt import UUIDT

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.initialization import create_account
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.schema_change.factory import build_schema_change_impact_repository
from infrahub.events.schema_change_action import SchemaChangeDiscardedEvent, SchemaChangeStagedEvent
from tests.adapters.event import ForwardingInfrahubEvent
from tests.helpers.schema_load import schema_file
from tests.helpers.test_app import TestInfrahubAppHoldingWorkflows

from .shared import (
    CARD_KIND,
    HEIGHT_ATTRIBUTE,
    POWER_SLOT_KIND,
    RACK_KIND,
    SERIAL_ATTRIBUTE,
    SERIAL_LABEL,
    SchemaChangeDataset,
    TestSchemaChangeBase,
    attribute_names,
    kind_with,
    load_kinds,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    import httpx
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices
    from tests.adapters.workflow import HoldingWorkflowExecution
    from tests.helpers.test_client import InfrahubTestClient

SERIAL_BRANCH = "add-serial"
NBR_CARDS = 12
NBR_CARDS_CHANGED_ON_BRANCH = 4
NBR_CARDS_CREATED_ON_DEFAULT_BRANCH = 30

ASSET_TAG_ATTRIBUTE = "asset_tag"
VENDOR_KIND = "TestingVendor"

NAME = {"name": "name", "kind": "Text"}
SERIAL = {"name": SERIAL_ATTRIBUTE, "kind": "Text", "optional": True}
ASSET_TAG = {"name": ASSET_TAG_ATTRIBUTE, "kind": "Text", "optional": True}
HEIGHT = {"name": HEIGHT_ATTRIBUTE, "kind": "Number", "optional": True}

CARD_WITH_SERIAL = kind_with("Card", SERIAL)
CARD_WITH_MANDATORY_SERIAL_AND_ASSET_TAG = kind_with("Card", {**SERIAL, "optional": False}, ASSET_TAG)
CARD_WITH_SERIAL_LABEL = kind_with("Card", {**SERIAL, "label": SERIAL_LABEL})
CARD_WITH_ASSET_TAG = kind_with("Card", ASSET_TAG)
CARD_WITH_VENDOR = {
    **kind_with("Card"),
    "relationships": [{"name": "vendor", "peer": VENDOR_KIND, "cardinality": "one", "optional": True}],
}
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


EMPTY_DIFF: dict[str, Any] = {"added": {}, "changed": {}, "removed": {}}


def card_attributes_diff(*, added: list[str], changed: dict[str, list[str]]) -> dict[str, Any]:
    """Return the schema diff of a change to these attributes of the card and to these properties of each."""
    return {
        "added": {},
        "changed": {
            CARD_KIND: {
                "added": {},
                "changed": {
                    "attributes": {
                        "added": dict.fromkeys(added),
                        "changed": {
                            name: {"added": {}, "changed": dict.fromkeys(properties), "removed": {}}
                            for name, properties in changed.items()
                        },
                        "removed": {},
                    }
                },
                "removed": {},
            }
        },
        "removed": {},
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
          diff
          data_changes { kind count more }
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

DISCARD = """
mutation {
  SchemaChangeStagedDiscard { ok }
}
"""


def operation(
    position: int,
    operation_type: str,
    element_name: str,
    *,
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


def validation(constraint_name: str, path: str, *, failing_node_ids: list[str] | None = None) -> dict[str, Any]:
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


def impact_without_step(
    *, invalid_operations: list[dict[str, Any]] | None = None, schema_error: str | None = None
) -> dict[str, Any]:
    """Return the fields of an impact, but its ID, that was calculated for operations that cannot be applied."""
    return {
        "status": "DONE",
        "error": None,
        "out_of_date": False,
        "invalid_operations": invalid_operations or [],
        "schema_error": schema_error,
        "diff": None,
        "data_changes": [],
        "steps": {"edges": []},
    }


@dataclass(frozen=True)
class StagedChange:
    """What a staging returned, and what the branch held just before it."""

    status_code: int
    schema_change_id: str | None
    task_id: str | None
    diff: dict[str, Any]
    schema_summary_before: dict[str, Any]
    node_counts_before: dict[str, int]
    events: list[tuple[str, str]]
    """The branch and the schema change of each staging event that the staging sent."""


class BranchState(StrEnum):
    OPEN = "open"
    MERGED = "merged"
    NEED_REBASE = "need-rebase"
    MERGING = "merging"


@dataclass(frozen=True)
class StageRefusal:
    name: str
    """Also the name of the branch of the case."""

    state: BranchState
    as_schema_owner: bool
    status_code: int
    message: str


STAGE_REFUSALS = [
    StageRefusal(
        name="account-without-manage-schema",
        state=BranchState.OPEN,
        as_schema_owner=False,
        status_code=403,
        message="You are not allowed to manage the schema",
    ),
    StageRefusal(
        name="merged-branch",
        state=BranchState.MERGED,
        as_schema_owner=True,
        status_code=422,
        message="Branch 'merged-branch' has been merged and is read-only. No modifications are allowed.",
    ),
    StageRefusal(
        name="branch-that-needs-a-rebase",
        state=BranchState.NEED_REBASE,
        as_schema_owner=True,
        status_code=422,
        message="Branch branch-that-needs-a-rebase must be rebased before any updates can be made",
    ),
    StageRefusal(
        name="branch-of-a-running-merge",
        state=BranchState.MERGING,
        as_schema_owner=True,
        status_code=422,
        message="Branch 'branch-of-a-running-merge' is being merged and is read-only. No modifications are allowed.",
    ),
]


async def stage(
    test_client: InfrahubTestClient, token: str, branch_name: str, *nodes: dict[str, Any]
) -> httpx.Response:
    """Stage one schema file that holds these definitions on a branch."""
    return await test_client.post(
        f"/api/schema/stage?branch={branch_name}",
        json={"schemas": [schema_file(*nodes)]},
        headers={"X-INFRAHUB-KEY": token},
    )


async def read_staged(client: InfrahubClient, branch_name: str) -> list[dict[str, Any]]:
    """Return every staged schema change that the query lists on a branch, with its impact."""
    result = await client.execute_graphql(query=STAGED_QUERY, branch_name=branch_name)
    listed = result["InfrahubSchemaChange"]
    assert listed["count"] == len(listed["edges"])
    return [edge["node"] for edge in listed["edges"]]


async def read_one_staged(client: InfrahubClient, branch_name: str) -> dict[str, Any]:
    [staged] = await read_staged(client, branch_name)
    return staged


async def recalculate(client: InfrahubClient, branch_name: str) -> None:
    result = await client.execute_graphql(query=CALCULATE, branch_name=branch_name)
    assert result["SchemaChangeStagedImpactCalculate"]["ok"] is True
    assert result["SchemaChangeStagedImpactCalculate"]["task"]["id"]


async def read_schema_summary(test_client: InfrahubTestClient, token: str, branch_name: str) -> dict[str, Any]:
    response = await test_client.get(f"/api/schema/summary?branch={branch_name}", headers={"X-INFRAHUB-KEY": token})
    assert response.status_code == 200
    return response.json()


async def count_nodes(client: InfrahubClient, branch_name: str) -> dict[str, int]:
    return {kind: await client.count(kind=kind, branch=branch_name) for kind in (CARD_KIND, POWER_SLOT_KIND, RACK_KIND)}


async def create_cards(client: InfrahubClient, names: list[str], *, branch_name: str) -> list[str]:
    """Create one card for each name on a branch in one request, and return their IDs in the order of the names."""
    creations = "\n".join(
        f'card_{index}: {CARD_KIND}Create(data: {{name: {{value: "{name}"}}}}) {{ object {{ id }} }}'
        for index, name in enumerate(names)
    )
    result = await client.execute_graphql(query=f"mutation {{ {creations} }}", branch_name=branch_name)
    return [result[f"card_{index}"]["object"]["id"] for index in range(len(names))]


async def set_serials(client: InfrahubClient, card_ids: list[str], *, branch_name: str) -> None:
    """Give each of these cards a serial on a branch, in one request."""
    updates = "\n".join(
        f'card_{index}: {CARD_KIND}Update(data: {{id: "{card_id}", {SERIAL_ATTRIBUTE}: {{value: "SN-{index}"}}}}) '
        "{ ok }"
        for index, card_id in enumerate(card_ids)
    )
    result = await client.execute_graphql(query=f"mutation {{ {updates} }}", branch_name=branch_name)
    assert all(update["ok"] for update in result.values())


def staging_events(events: ForwardingInfrahubEvent) -> list[tuple[str, str]]:
    return [
        (event.branch_name, event.schema_change_id)
        for event in events.events
        if isinstance(event, SchemaChangeStagedEvent)
    ]


def discard_events(events: ForwardingInfrahubEvent) -> list[tuple[str, str]]:
    return [
        (event.branch_name, event.schema_change_id)
        for event in events.events
        if isinstance(event, SchemaChangeDiscardedEvent)
    ]


class TestStagedSchemaChange(TestInfrahubAppHoldingWorkflows, TestSchemaChangeBase):
    """Stages schema changes on branches of a schema whose card has an optional serial, with twelve cards without one.

    The tests run in the order of the file: each test of the branch `add-serial` reads what the tests before it left.
    """

    @pytest.fixture(scope="class")
    def events(self, service: InfrahubServices) -> Iterator[ForwardingInfrahubEvent]:
        original = service.event
        recorder = ForwardingInfrahubEvent(delegate=original)
        service.event = recorder
        try:
            yield recorder
        finally:
            service.event = original

    @pytest.fixture(scope="class")
    async def card_ids(self, client: InfrahubClient, schema_change_dataset: SchemaChangeDataset) -> list[str]:
        """The cards of the default branch, none with a serial, in the order of their IDs."""
        await load_kinds(client, CARD_WITH_SERIAL, branch_name=registry.default_branch)
        created = await create_cards(
            client,
            [f"card-{index}" for index in range(NBR_CARDS - len(schema_change_dataset.card_ids))],
            branch_name=registry.default_branch,
        )
        return sorted([*schema_change_dataset.card_ids, *created])

    @pytest.fixture(scope="class")
    async def reader_token(self, db: InfrahubDatabase, initialize_registry: None) -> str:
        """The token of an account that is in no group, so it holds no permission."""
        token = str(UUIDT())
        await create_account(db=db, name="reader", password="testing_reader_password", token_value=token)
        return token

    @pytest.fixture(scope="class")
    async def staged_serial(
        self,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        card_ids: list[str],
        events: ForwardingInfrahubEvent,
    ) -> StagedChange:
        """Stage a mandatory serial and a new attribute of the card on a new branch."""
        await client.branch.create(branch_name=SERIAL_BRANCH)
        schema_summary_before = await read_schema_summary(test_client, api_admin_token, SERIAL_BRANCH)
        node_counts_before = await count_nodes(client, SERIAL_BRANCH)
        nbr_events_before = len(staging_events(events))

        response = await stage(test_client, api_admin_token, SERIAL_BRANCH, CARD_WITH_MANDATORY_SERIAL_AND_ASSET_TAG)

        body = response.json()
        return StagedChange(
            status_code=response.status_code,
            schema_change_id=body["schema_change_id"],
            task_id=body["task_id"],
            diff=body["diff"],
            schema_summary_before=schema_summary_before,
            node_counts_before=node_counts_before,
            events=staging_events(events)[nbr_events_before:],
        )

    async def test_staging_returns_the_schema_change_and_the_task_and_sends_one_event(
        self, client: InfrahubClient, staged_serial: StagedChange
    ) -> None:
        assert staged_serial.status_code == 202
        assert staged_serial.task_id is not None
        assert staged_serial.diff == card_attributes_diff(
            added=[ASSET_TAG_ATTRIBUTE], changed={SERIAL_ATTRIBUTE: ["optional"]}
        )
        staged = await read_one_staged(client, SERIAL_BRANCH)
        assert staged_serial.schema_change_id == staged["id"]
        assert staged_serial.events == [(SERIAL_BRANCH, staged["id"])]

    async def test_staged_change_lists_its_operations_migration_counts_and_every_validation_with_its_failing_nodes(
        self, client: InfrahubClient, staged_serial: StagedChange, card_ids: list[str]
    ) -> None:
        staged = await read_one_staged(client, SERIAL_BRANCH)

        impact_id = staged["impact"].pop("id")
        assert impact_id
        assert staged == {
            "id": staged_serial.schema_change_id,
            "status": "STAGED",
            "version": None,
            "expected_version": 3,
            "operations": {
                "edges": [
                    operation(
                        0,
                        "ELEMENT_PROPERTY",
                        SERIAL_ATTRIBUTE,
                        property_name="optional",
                        value=False,
                        previous_value=True,
                    ),
                    operation(1, "ELEMENT_ADD", ASSET_TAG_ATTRIBUTE, value=asset_tag_definition(order_weight=2000)),
                ]
            },
            "impact": {
                "status": "DONE",
                "error": None,
                "out_of_date": False,
                "invalid_operations": [],
                "schema_error": None,
                "diff": staged_serial.diff,
                "data_changes": [{"kind": CARD_KIND, "count": 0, "more": False}],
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
                                        validation("node.attribute.add", f"schema/{CARD_KIND}/{ASSET_TAG_ATTRIBUTE}"),
                                        validation(
                                            "attribute.optional.update",
                                            f"schema/{CARD_KIND}/{SERIAL_ATTRIBUTE}/optional",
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

    async def test_staging_leaves_the_schema_and_the_nodes_of_the_branch_unchanged(
        self, client: InfrahubClient, test_client: InfrahubTestClient, api_admin_token: str, staged_serial: StagedChange
    ) -> None:
        assert staged_serial.node_counts_before == {CARD_KIND: NBR_CARDS, POWER_SLOT_KIND: 2, RACK_KIND: 1}
        assert await count_nodes(client, SERIAL_BRANCH) == staged_serial.node_counts_before
        assert (
            await read_schema_summary(test_client, api_admin_token, SERIAL_BRANCH)
            == staged_serial.schema_summary_before
        )
        assert attribute_names(CARD_KIND, branch_name=SERIAL_BRANCH) == ["name", SERIAL_ATTRIBUTE]

    async def test_staging_a_file_equal_to_the_schema_of_the_branch_keeps_the_staged_change_and_its_impact(
        self,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        workflow_local: HoldingWorkflowExecution,
        events: ForwardingInfrahubEvent,
        staged_serial: StagedChange,
    ) -> None:
        staged_before = await read_one_staged(client, SERIAL_BRANCH)
        events_before = staging_events(events)

        with workflow_local.hold() as held:
            response = await stage(test_client, api_admin_token, SERIAL_BRANCH, CARD_WITH_SERIAL)

        assert response.status_code == 202
        assert response.json() == {"schema_change_id": None, "task_id": None, "diff": EMPTY_DIFF, "warnings": []}
        assert held == []
        assert staging_events(events) == events_before
        assert await read_one_staged(client, SERIAL_BRANCH) == staged_before

    async def test_impact_counts_the_cards_changed_on_its_branch_and_stays_up_to_date(
        self, client: InfrahubClient, staged_serial: StagedChange, card_ids: list[str]
    ) -> None:
        await set_serials(client, card_ids[:NBR_CARDS_CHANGED_ON_BRANCH], branch_name=SERIAL_BRANCH)
        await create_cards(
            client,
            [f"later-card-{index}" for index in range(NBR_CARDS_CREATED_ON_DEFAULT_BRANCH)],
            branch_name=registry.default_branch,
        )

        impact = (await read_one_staged(client, SERIAL_BRANCH))["impact"]

        assert impact["data_changes"] == [{"kind": CARD_KIND, "count": NBR_CARDS_CHANGED_ON_BRANCH, "more": False}]
        assert impact["out_of_date"] is False

    async def test_schema_load_on_the_branch_sets_the_impact_out_of_date(
        self, client: InfrahubClient, staged_serial: StagedChange
    ) -> None:
        await load_kinds(client, RACK_WITH_HEIGHT, branch_name=SERIAL_BRANCH)

        staged = await read_one_staged(client, SERIAL_BRANCH)

        assert staged["id"] == staged_serial.schema_change_id
        assert staged["impact"]["out_of_date"] is True

    async def test_staging_another_file_replaces_the_staged_change_and_its_impact(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        staged_serial: StagedChange,
    ) -> None:
        replaced = await read_one_staged(client, SERIAL_BRANCH)

        response = await stage(test_client, api_admin_token, SERIAL_BRANCH, CARD_WITH_SERIAL_LABEL)

        assert response.status_code == 202
        schema_change_id = response.json()["schema_change_id"]
        assert schema_change_id not in {None, staged_serial.schema_change_id}
        staged = await read_one_staged(client, SERIAL_BRANCH)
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
                        0,
                        "ELEMENT_PROPERTY",
                        SERIAL_ATTRIBUTE,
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
                "diff": card_attributes_diff(added=[], changed={SERIAL_ATTRIBUTE: ["label"]}),
                "data_changes": [],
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
        staged_serial: StagedChange,
    ) -> None:
        with workflow_local.hold() as held:
            await recalculate(client, SERIAL_BRANCH)
            recalculated_impact_id = (await read_one_staged(client, SERIAL_BRANCH))["impact"]["id"]
            response = await stage(test_client, api_admin_token, SERIAL_BRANCH, CARD_WITH_ASSET_TAG)
        assert response.status_code == 202
        recalculation, calculation = held

        await workflow_local.run(recalculation)

        staged = await read_one_staged(client, SERIAL_BRANCH)
        assert staged["id"] == response.json()["schema_change_id"]
        assert staged["impact"]["id"] != recalculated_impact_id
        assert staged["impact"]["status"] == "RUNNING"
        assert staged["impact"]["steps"] == {"edges": []}
        impacts = build_schema_change_impact_repository(db=db)
        assert await impacts.get_impact(impact_id=recalculated_impact_id) is None

        await workflow_local.run(calculation)

        calculated = await read_one_staged(client, SERIAL_BRANCH)
        assert calculated["id"] == staged["id"]
        assert calculated["impact"]["id"] == staged["impact"]["id"]
        assert calculated["impact"]["status"] == "DONE"
        assert calculated["impact"]["diff"] == card_attributes_diff(added=[ASSET_TAG_ATTRIBUTE], changed={})
        assert await impacts.get_impact(impact_id=recalculated_impact_id) is None

    async def test_discard_deletes_the_staged_change_and_its_impact_and_sends_one_event(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        events: ForwardingInfrahubEvent,
        staged_serial: StagedChange,
    ) -> None:
        staged = await read_one_staged(client, SERIAL_BRANCH)
        schema_summary_before = await read_schema_summary(test_client, api_admin_token, SERIAL_BRANCH)
        node_counts_before = await count_nodes(client, SERIAL_BRANCH)
        events_before = discard_events(events)

        result = await client.execute_graphql(query=DISCARD, branch_name=SERIAL_BRANCH)

        assert result == {"SchemaChangeStagedDiscard": {"ok": True}}
        assert await read_staged(client, SERIAL_BRANCH) == []
        assert await build_schema_change_impact_repository(db=db).get_impact(impact_id=staged["impact"]["id"]) is None
        assert discard_events(events) == [*events_before, (SERIAL_BRANCH, staged["id"])]
        assert await read_schema_summary(test_client, api_admin_token, SERIAL_BRANCH) == schema_summary_before
        assert await count_nodes(client, SERIAL_BRANCH) == node_counts_before

    async def test_rebase_of_the_branch_sets_the_impact_out_of_date(
        self, client: InfrahubClient, test_client: InfrahubTestClient, api_admin_token: str, card_ids: list[str]
    ) -> None:
        branch_name = "rebased-with-a-staged-change"
        await client.branch.create(branch_name=branch_name)
        response = await stage(test_client, api_admin_token, branch_name, CARD_WITH_ASSET_TAG)
        assert response.status_code == 202
        assert (await read_one_staged(client, branch_name))["impact"]["out_of_date"] is False

        assert await client.branch.rebase(branch_name=branch_name)

        staged = await read_one_staged(client, branch_name)
        assert staged["id"] == response.json()["schema_change_id"]
        assert staged["impact"]["out_of_date"] is True

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in STAGE_REFUSALS])
    async def test_staging_is_refused_and_stores_nothing(
        self,
        case: StageRefusal,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        service: InfrahubServices,
        api_admin_token: str,
        reader_token: str,
        events: ForwardingInfrahubEvent,
        card_ids: list[str],
    ) -> None:
        await client.branch.create(branch_name=case.name)
        events_before = staging_events(events)
        merge_write_blocker = MergeWriteBlocker(cache=service.cache)
        stored_branch = registry.get_branch_from_registry(branch=case.name)
        match case.state:
            case BranchState.OPEN:
                pass
            case BranchState.MERGED:
                stored_branch.status = BranchStatus.MERGED
                await stored_branch.save(db=db)
            case BranchState.NEED_REBASE:
                stored_branch.status = BranchStatus.NEED_REBASE
                await stored_branch.save(db=db)
            case BranchState.MERGING:
                await merge_write_blocker.set(branch=case.name, state=MergeProtectionState.MERGING)

        try:
            response = await stage(
                test_client,
                api_admin_token if case.as_schema_owner else reader_token,
                case.name,
                CARD_WITH_ASSET_TAG,
            )
        finally:
            await merge_write_blocker.delete()

        assert response.status_code == case.status_code
        assert [error["message"] for error in response.json()["errors"]] == [case.message]
        assert await read_staged(client, case.name) == []
        assert staging_events(events) == events_before

    async def test_impact_names_the_operation_whose_previous_value_the_branch_no_longer_holds(
        self, client: InfrahubClient, test_client: InfrahubTestClient, api_admin_token: str, card_ids: list[str]
    ) -> None:
        branch_name = "label-changed-after-staging"
        await client.branch.create(branch_name=branch_name)
        response = await stage(test_client, api_admin_token, branch_name, CARD_WITH_SERIAL_LABEL)
        assert response.status_code == 202
        await load_kinds(client, kind_with("Card", {**SERIAL, "label": "S/N"}), branch_name=branch_name)

        await recalculate(client, branch_name)

        staged = await read_one_staged(client, branch_name)
        del staged["impact"]["id"]
        assert staged["impact"] == impact_without_step(
            invalid_operations=[{"position": 0, "reason": "VALUE_CHANGED", "current_value": "S/N"}]
        )

    async def test_impact_names_the_operation_that_adds_an_attribute_the_branch_now_holds(
        self, client: InfrahubClient, test_client: InfrahubTestClient, api_admin_token: str, card_ids: list[str]
    ) -> None:
        branch_name = "attribute-added-after-staging"
        await client.branch.create(branch_name=branch_name)
        response = await stage(test_client, api_admin_token, branch_name, CARD_WITH_ASSET_TAG)
        assert response.status_code == 202
        await load_kinds(client, CARD_WITH_ASSET_TAG, branch_name=branch_name)

        await recalculate(client, branch_name)

        staged = await read_one_staged(client, branch_name)
        del staged["impact"]["id"]
        [invalid_operation] = staged["impact"]["invalid_operations"]
        assert invalid_operation["current_value"].pop("id")
        assert staged["impact"] == impact_without_step(
            invalid_operations=[
                {
                    "position": 0,
                    "reason": "ELEMENT_EXISTS",
                    "current_value": {
                        **asset_tag_definition(order_weight=3000),
                        "label": "Asset Tag",
                        "branch": "aware",
                    },
                }
            ]
        )

    async def test_impact_holds_the_schema_error_of_a_relationship_to_a_kind_the_branch_removed(
        self, client: InfrahubClient, test_client: InfrahubTestClient, api_admin_token: str, card_ids: list[str]
    ) -> None:
        branch_name = "peer-removed-after-staging"
        await client.branch.create(branch_name=branch_name)
        await load_kinds(client, kind_with("Vendor", NAME), branch_name=branch_name)
        response = await stage(test_client, api_admin_token, branch_name, CARD_WITH_VENDOR)
        assert response.status_code == 202
        await load_kinds(client, {**kind_with("Vendor"), "state": "absent"}, branch_name=branch_name)

        await recalculate(client, branch_name)

        staged = await read_one_staged(client, branch_name)
        del staged["impact"]["id"]
        assert staged["impact"] == impact_without_step(
            schema_error=f"Unable to find the schema '{VENDOR_KIND}' in the registry"
        )

    async def test_merge_into_the_default_branch_sets_the_impact_staged_on_it_out_of_date(
        self, client: InfrahubClient, test_client: InfrahubTestClient, api_admin_token: str, card_ids: list[str]
    ) -> None:
        source_branch = "merged-into-the-default-branch"
        await client.branch.create(branch_name=source_branch)
        await load_kinds(client, RACK_WITH_HEIGHT, branch_name=source_branch)
        response = await stage(test_client, api_admin_token, registry.default_branch, CARD_WITH_ASSET_TAG)
        assert response.status_code == 202
        assert (await read_one_staged(client, registry.default_branch))["impact"]["out_of_date"] is False

        assert await client.branch.merge(branch_name=source_branch)

        staged = await read_one_staged(client, registry.default_branch)
        assert staged["id"] == response.json()["schema_change_id"]
        assert staged["impact"]["out_of_date"] is True
