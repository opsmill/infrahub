from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from operator import itemgetter
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import SchemaOperationCause
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeApplicationType
from infrahub.core.schema_change.factory import (
    build_schema_change_history_reader,
    build_schema_change_impact_repository,
)
from infrahub.core.schema_change.staging.staged_schema_cache_registry import get_staged_schema_cache
from infrahub.database.validation import verify_graph
from infrahub.events.schema_action import SchemaUpdatedEvent
from infrahub.events.schema_change_action import (
    SchemaChangeAppliedEvent,
    SchemaChangeDiscardedEvent,
    SchemaChangeStagedEvent,
)
from infrahub.exceptions import MigrationError, StagedSchemaChangeNotAppliedError
from infrahub.workers.dependencies import build_event_service
from tests.adapters.event import ForwardingInfrahubEvent
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema_change import read_applications_with_migrations
from tests.helpers.schema_load import schema_file
from tests.helpers.test_app import TestInfrahubAppHoldingWorkflows

from .shared import (
    CARD_KIND,
    HEIGHT_ATTRIBUTE,
    POWER_SLOT_KIND,
    RACK_KIND,
    SERIAL_ATTRIBUTE,
    SERIAL_LABEL,
    SLOT_KIND,
    AttributeAddFailure,
    SchemaChangeDataset,
    TestSchemaChangeBase,
    attribute_names,
    kind_with,
    load_kinds,
    without_attribute,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

    import httpx
    from fast_depends import Provider
    from infrahub_sdk import InfrahubClient

    from infrahub.core.schema_change.models import CausedMigration
    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices
    from tests.adapters.workflow import HeldWorkflow, HoldingWorkflowExecution
    from tests.helpers.test_client import InfrahubTestClient

SERIAL_BRANCH = "add-serial"
LABEL_CHANGED_BRANCH = "label-changed-after-staging"
NBR_CARDS = 12
NBR_CARDS_CHANGED_ON_BRANCH = 4

ASSET_TAG_ATTRIBUTE = "asset_tag"
VENDOR_KIND = "TestingVendor"
BOARD_KIND = "TestingBoard"
VERIFIED_KINDS = [CARD_KIND, RACK_KIND, *INTERNAL_SCHEMA_NODE_KINDS]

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
RACK_WITHOUT_SLOTS = {**kind_with("Rack"), "relationships": [{"name": "slots", "peer": SLOT_KIND, "state": "absent"}]}
SLOT_OF_A_BOARD = {
    **kind_with("Slot"),
    "relationships": [
        {
            "name": "card",
            "peer": BOARD_KIND,
            "identifier": "slot__card",
            "cardinality": "one",
            "optional": True,
            "direction": "outbound",
        }
    ],
}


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

MISSING_SERIAL_REFUSAL = (
    f"The validation attribute.optional.update of the attribute '{SERIAL_ATTRIBUTE}' of '{CARD_KIND}' failed for "
    f"{NBR_CARDS} objects. Cause: the change of 'optional' on the attribute '{SERIAL_ATTRIBUTE}' of '{CARD_KIND}'.\n"
    "Fix the objects that fail these validations, and apply again."
)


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

DISCARD = """
mutation ($schema_change_id: String!) {
  SchemaChangeStagedDiscard(schema_change_id: $schema_change_id) { ok }
}
"""

APPLY = """
mutation ($schema_change_id: String!) {
  SchemaChangeStagedApply(schema_change_id: $schema_change_id) { ok task { id } }
}
"""

SCHEMA_CHANGES_QUERY = """
query {
  InfrahubSchemaChange(limit: 50) {
    edges {
      node {
        id
        status
        version
        applied_at
        parent { id version }
        impact { id status steps { edges { node { status } } } }
        steps { edges { node { status at error application { type status at error } } } }
      }
    }
  }
}
"""

APPLIED_QUERY = """
query {
  InfrahubSchemaChange(status: [APPLIED], limit: 50) { edges { node { id version } } }
}
"""

CARDS_QUERY = f"""
query {{
  {CARD_KIND} {{ edges {{ node {{ id name {{ value }} {SERIAL_ATTRIBUTE} {{ value }} }} }} }}
}}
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
        "data_changed": False,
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


async def read_schema_summary(*, test_client: InfrahubTestClient, token: str, branch_name: str) -> dict[str, Any]:
    response = await test_client.get(f"/api/schema/summary?branch={branch_name}", headers={"X-INFRAHUB-KEY": token})
    assert response.status_code == 200
    return response.json()


async def count_nodes(*, client: InfrahubClient, branch_name: str) -> dict[str, int]:
    return {kind: await client.count(kind=kind, branch=branch_name) for kind in (CARD_KIND, POWER_SLOT_KIND, RACK_KIND)}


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


async def request_apply(
    *, client: InfrahubClient, workflow_local: HoldingWorkflowExecution, branch_name: str, schema_change_id: str
) -> HeldWorkflow:
    """Request the apply of the schema change staged on a branch, and return its workflow, held and not run."""
    with workflow_local.hold() as held:
        result = await client.execute_graphql(
            query=APPLY, branch_name=branch_name, variables={"schema_change_id": schema_change_id}
        )
    assert result["SchemaChangeStagedApply"]["ok"] is True
    assert result["SchemaChangeStagedApply"]["task"]["id"]
    [apply] = held
    return apply


async def read_schema_change(*, client: InfrahubClient, branch_name: str, schema_change_id: str) -> dict[str, Any]:
    """Return one schema change that the query lists on a branch, with its impact and the steps of its applications."""
    result = await client.execute_graphql(query=SCHEMA_CHANGES_QUERY, branch_name=branch_name)
    [schema_change] = [
        edge["node"] for edge in result["InfrahubSchemaChange"]["edges"] if edge["node"]["id"] == schema_change_id
    ]
    return schema_change


def application_steps(schema_change: dict[str, Any]) -> list[tuple[str, str, str, str | None]]:
    """Return the status of each step of a schema change, with the type, the status and the error of its application."""
    return [
        (
            edge["node"]["status"],
            edge["node"]["application"]["type"],
            edge["node"]["application"]["status"],
            edge["node"]["application"]["error"],
        )
        for edge in schema_change["steps"]["edges"]
    ]


def exactly(text: str) -> str:
    """Return a pattern that matches only this text."""
    return f"^{re.escape(text)}$"


async def read_latest_applied(*, client: InfrahubClient, branch_name: str) -> dict[str, Any]:
    """Return the ID and the version of the applied schema change with the highest version that the query lists on a branch."""
    result = await client.execute_graphql(query=APPLIED_QUERY, branch_name=branch_name)
    return max((edge["node"] for edge in result["InfrahubSchemaChange"]["edges"]), key=itemgetter("version"))


def planned_node_counts(staged: dict[str, Any]) -> list[tuple[str, list[tuple[str, int, int]]]]:
    """Return the name of each migration that an impact plans, with the kind, the node count and the deleted count of each kind."""
    [step] = staged["impact"]["steps"]["edges"]
    return sorted(
        (
            migration["node"]["migration_name"],
            [
                (kind_count["kind"], kind_count["node_count"], kind_count["deleted_count"])
                for kind_count in migration["node"]["kind_counts"]
            ],
        )
        for migration in step["node"]["migrations"]["edges"]
    )


async def read_applied_migrations(*, db: InfrahubDatabase, schema_change_id: str) -> list[CausedMigration]:
    """Return the migration records of the apply that applied a schema change, each with its causes."""
    applications = (await read_applications_with_migrations(db=db, schema_change_ids=[schema_change_id]))[
        schema_change_id
    ]
    [applied] = [
        application
        for application in applications
        if (application.application.application_type, application.application.status)
        == (SchemaChangeApplicationType.APPLY, SchemaChangeApplicationStatus.APPLIED)
    ]
    pages = await build_schema_change_history_reader(db=db).list_migrations(
        step_ids=[step.uuid for step in applied.steps], limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT, offset=0
    )
    return [caused for step in applied.steps for caused in pages[step.uuid].migrations]


async def applied_node_counts(*, db: InfrahubDatabase, schema_change_id: str) -> list[tuple[str, str, int | None]]:
    """Return the name, the kind and the number of nodes changed of each migration record of the apply that applied a schema change."""
    return sorted(
        (caused.migration.migration_name, caused.migration.schema_kind, caused.migration.nbr_migrations_executed)
        for caused in await read_applied_migrations(db=db, schema_change_id=schema_change_id)
    )


async def applied_migration_causes(
    *, db: InfrahubDatabase, schema_change_id: str
) -> list[tuple[str, list[tuple[int, SchemaOperationCause]]]]:
    """Return the name of each migration record of the apply of a schema change, with the operations that caused it."""
    return sorted(
        (
            caused.migration.migration_name,
            [(cause.operation_position, cause.cause) for cause in caused.causes],
        )
        for caused in await read_applied_migrations(db=db, schema_change_id=schema_change_id)
    )


def with_the_id_that_the_store_gave(
    *, staged_schema: dict[str, Any], applied_schema: dict[str, Any], kind: str, attribute_name: str
) -> dict[str, Any]:
    """Return a copy of a staged schema response with the ID that the apply stored for an added attribute, and the hashes that include it.

    The staged schema cannot hold the ID, which the database gives the attribute when the apply stores it.
    """
    expected = copy.deepcopy(staged_schema)
    [staged_node] = [node for node in expected["nodes"] if node["kind"] == kind]
    [applied_node] = [node for node in applied_schema["nodes"] if node["kind"] == kind]
    [staged_attribute] = [attribute for attribute in staged_node["attributes"] if attribute["name"] == attribute_name]
    [applied_attribute] = [attribute for attribute in applied_node["attributes"] if attribute["name"] == attribute_name]
    assert staged_attribute["id"] is None
    staged_attribute["id"] = applied_attribute["id"]
    staged_node["hash"] = applied_node["hash"]
    expected["main"] = applied_schema["main"]
    return expected


APPLY_MIGRATION_FAILURE = "The asset tag of the cards could not be added"


class TestStagedSchemaChangeBase(TestInfrahubAppHoldingWorkflows, TestSchemaChangeBase):
    """Gives the card of the rack schema an optional serial, with twelve cards without one on the default branch."""

    @pytest.fixture(scope="class")
    def events(self, service: InfrahubServices, dependency_provider: Provider) -> Iterator[ForwardingInfrahubEvent]:
        """Records the events that the API and the flows send."""
        original = service.event
        recorder = ForwardingInfrahubEvent(delegate=original)
        service.event = recorder
        try:
            with override_dependency(build_event_service, lambda: recorder, dependency_provider=dependency_provider):
                yield recorder
        finally:
            service.event = original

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


class TestStagedSchemaChange(TestStagedSchemaChangeBase):
    """Stages schema changes on branches of a schema whose card has an optional serial, with twelve cards without one.

    The tests run in the order of the file: each test of the branch `add-serial` reads what the tests before it left.
    """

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
        schema_summary_before = await read_schema_summary(
            test_client=test_client, token=api_admin_token, branch_name=SERIAL_BRANCH
        )
        node_counts_before = await count_nodes(client=client, branch_name=SERIAL_BRANCH)
        nbr_events_before = len(staging_events(events))

        response = await stage(
            test_client=test_client,
            token=api_admin_token,
            branch_name=SERIAL_BRANCH,
            nodes=[CARD_WITH_MANDATORY_SERIAL_AND_ASSET_TAG],
        )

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
        staged = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)
        assert staged_serial.schema_change_id == staged["id"]
        assert staged_serial.events == [(SERIAL_BRANCH, staged["id"])]

    async def test_staged_change_lists_its_operations_migration_counts_and_every_validation_with_its_failing_nodes(
        self, client: InfrahubClient, staged_serial: StagedChange, card_ids: list[str]
    ) -> None:
        staged = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)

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

    async def test_staging_leaves_the_schema_and_the_nodes_of_the_branch_unchanged(
        self, client: InfrahubClient, test_client: InfrahubTestClient, api_admin_token: str, staged_serial: StagedChange
    ) -> None:
        assert staged_serial.node_counts_before == {CARD_KIND: NBR_CARDS, POWER_SLOT_KIND: 2, RACK_KIND: 1}
        assert await count_nodes(client=client, branch_name=SERIAL_BRANCH) == staged_serial.node_counts_before
        assert (
            await read_schema_summary(test_client=test_client, token=api_admin_token, branch_name=SERIAL_BRANCH)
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
        staged_before = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)
        events_before = staging_events(events)

        with workflow_local.hold() as held:
            response = await stage(
                test_client=test_client, token=api_admin_token, branch_name=SERIAL_BRANCH, nodes=[CARD_WITH_SERIAL]
            )

        assert response.status_code == 202
        assert response.json() == {"schema_change_id": None, "task_id": None, "diff": EMPTY_DIFF, "warnings": []}
        assert held == []
        assert staging_events(events) == events_before
        assert await read_one_staged(client=client, branch_name=SERIAL_BRANCH) == staged_before

    async def test_impact_reads_the_cards_changed_on_its_branch_only_and_stays_up_to_date(
        self, client: InfrahubClient, staged_serial: StagedChange, card_ids: list[str]
    ) -> None:
        await set_serials(client=client, card_ids=card_ids, branch_name=registry.default_branch)
        after_the_default_branch = (await read_one_staged(client=client, branch_name=SERIAL_BRANCH))["impact"]
        await set_serials(client=client, card_ids=card_ids[:NBR_CARDS_CHANGED_ON_BRANCH], branch_name=SERIAL_BRANCH)

        impact = (await read_one_staged(client=client, branch_name=SERIAL_BRANCH))["impact"]

        assert (after_the_default_branch["data_changed"], impact["data_changed"]) == (False, True)
        assert impact["out_of_date"] is False

    async def test_forced_schema_load_on_the_branch_keeps_the_change_staged_and_sets_its_impact_out_of_date(
        self, db: InfrahubDatabase, client: InfrahubClient, staged_serial: StagedChange
    ) -> None:
        await load_kinds(client, RACK_WITH_HEIGHT, branch_name=SERIAL_BRANCH, force=True)
        await verify_graph(db=db, kinds=VERIFIED_KINDS)

        staged = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)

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
        replaced = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)

        response = await stage(
            test_client=test_client, token=api_admin_token, branch_name=SERIAL_BRANCH, nodes=[CARD_WITH_SERIAL_LABEL]
        )

        assert response.status_code == 202
        schema_change_id = response.json()["schema_change_id"]
        assert schema_change_id not in {None, staged_serial.schema_change_id}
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
        staged_serial: StagedChange,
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

    async def test_discard_deletes_the_staged_change_and_its_impact_and_sends_one_event(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        events: ForwardingInfrahubEvent,
        staged_serial: StagedChange,
    ) -> None:
        staged = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)
        schema_summary_before = await read_schema_summary(
            test_client=test_client, token=api_admin_token, branch_name=SERIAL_BRANCH
        )
        node_counts_before = await count_nodes(client=client, branch_name=SERIAL_BRANCH)
        events_before = discard_events(events)

        result = await client.execute_graphql(
            query=DISCARD, branch_name=SERIAL_BRANCH, variables={"schema_change_id": staged["id"]}
        )

        assert result == {"SchemaChangeStagedDiscard": {"ok": True}}
        assert await read_staged(client=client, branch_name=SERIAL_BRANCH) == []
        assert await build_schema_change_impact_repository(db=db).get_impact(impact_id=staged["impact"]["id"]) is None
        assert discard_events(events) == [*events_before, (SERIAL_BRANCH, staged["id"])]
        assert (
            await read_schema_summary(test_client=test_client, token=api_admin_token, branch_name=SERIAL_BRANCH)
            == schema_summary_before
        )
        assert await count_nodes(client=client, branch_name=SERIAL_BRANCH) == node_counts_before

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

    async def test_staged_removal_of_an_attribute_counts_the_values_that_its_migration_would_delete(
        self, client: InfrahubClient, test_client: InfrahubTestClient, api_admin_token: str, card_ids: list[str]
    ) -> None:
        branch_name = "serial-removed"
        await client.branch.create(branch_name=branch_name)

        response = await stage(
            test_client=test_client,
            token=api_admin_token,
            branch_name=branch_name,
            nodes=[without_attribute(CARD_WITH_SERIAL, SERIAL_ATTRIBUTE)],
        )

        assert response.status_code == 202
        staged = await read_one_staged(client=client, branch_name=branch_name)
        [step] = staged["impact"]["steps"]["edges"]
        assert step["node"]["migrations"] == {
            "edges": [
                {
                    "node": {
                        "migration_name": "node.attribute.remove",
                        "path": f"schema/{CARD_KIND}/{SERIAL_ATTRIBUTE}",
                        "status": "PLANNED",
                        "kind_counts": [{"kind": CARD_KIND, "node_count": NBR_CARDS, "deleted_count": NBR_CARDS}],
                    }
                }
            ]
        }
        assert attribute_names(CARD_KIND, branch_name=branch_name) == ["name", SERIAL_ATTRIBUTE]

    async def test_impact_of_a_staged_kind_rename_counts_the_nodes_changed_under_the_name_the_branch_holds(
        self, client: InfrahubClient, test_client: InfrahubTestClient, api_admin_token: str, card_ids: list[str]
    ) -> None:
        branch_name = "card-renamed"
        await client.branch.create(branch_name=branch_name)
        card_schema = registry.schema.get(name=CARD_KIND, branch=branch_name, duplicate=False)
        response = await stage(
            test_client=test_client,
            token=api_admin_token,
            branch_name=branch_name,
            nodes=[{**kind_with("Board", ASSET_TAG), "id": card_schema.id}],
            generics=[SLOT_OF_A_BOARD],
        )
        assert response.status_code == 202, response.json()

        impact_before = (await read_one_staged(client=client, branch_name=branch_name))["impact"]
        await set_serials(
            client=client, card_ids=card_ids[:NBR_CARDS_CHANGED_ON_BRANCH], branch_name=branch_name, prefix="BOARD"
        )

        impact = (await read_one_staged(client=client, branch_name=branch_name))["impact"]
        assert (impact_before["data_changed"], impact["data_changed"]) == (False, True)
        assert impact["out_of_date"] is False

    async def test_impact_names_the_operation_whose_previous_value_the_branch_no_longer_holds(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        card_ids: list[str],
    ) -> None:
        branch_name = LABEL_CHANGED_BRANCH
        await client.branch.create(branch_name=branch_name)
        response = await stage(
            test_client=test_client, token=api_admin_token, branch_name=branch_name, nodes=[CARD_WITH_SERIAL_LABEL]
        )
        assert response.status_code == 202
        await load_kinds(client, kind_with("Card", {**SERIAL, "label": "S/N"}), branch_name=branch_name, force=True)
        await verify_graph(db=db, kinds=VERIFIED_KINDS)

        await recalculate(client=client, branch_name=branch_name)

        staged = await read_one_staged(client=client, branch_name=branch_name)
        del staged["impact"]["id"]
        assert staged["impact"] == impact_without_step(
            invalid_operations=[{"position": 0, "reason": "VALUE_CHANGED", "current_value": "S/N"}]
        )

    async def test_impact_holds_the_schema_error_of_a_relationship_to_a_kind_the_branch_removed(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        card_ids: list[str],
    ) -> None:
        branch_name = "peer-removed-after-staging"
        await client.branch.create(branch_name=branch_name)
        await load_kinds(client, kind_with("Vendor", NAME), branch_name=branch_name)
        response = await stage(
            test_client=test_client, token=api_admin_token, branch_name=branch_name, nodes=[CARD_WITH_VENDOR]
        )
        assert response.status_code == 202
        await load_kinds(client, {**kind_with("Vendor"), "state": "absent"}, branch_name=branch_name, force=True)
        await verify_graph(db=db, kinds=VERIFIED_KINDS)

        await recalculate(client=client, branch_name=branch_name)

        staged = await read_one_staged(client=client, branch_name=branch_name)
        del staged["impact"]["id"]
        assert staged["impact"] == impact_without_step(
            schema_error=f"Unable to find the schema '{VENDOR_KIND}' in the registry"
        )

    async def test_merge_into_the_default_branch_sets_the_impact_staged_on_it_out_of_date(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        card_ids: list[str],
    ) -> None:
        source_branch = "merged-into-the-default-branch"
        await client.branch.create(branch_name=source_branch)
        await load_kinds(client, RACK_WITH_HEIGHT, branch_name=source_branch)
        response = await stage(
            test_client=test_client,
            token=api_admin_token,
            branch_name=registry.default_branch,
            nodes=[CARD_WITH_ASSET_TAG],
        )
        assert response.status_code == 202
        assert (await read_one_staged(client=client, branch_name=registry.default_branch))["impact"][
            "out_of_date"
        ] is False

        assert await client.branch.merge(branch_name=source_branch)
        await verify_graph(db=db, kinds=VERIFIED_KINDS)

        staged = await read_one_staged(client=client, branch_name=registry.default_branch)
        assert staged["id"] == response.json()["schema_change_id"]
        assert staged["impact"]["out_of_date"] is True


class TestApplyStagedSchemaChange(TestStagedSchemaChangeBase):
    """Applies the change staged on `add-serial` that makes the serial of the card mandatory and adds an asset tag.

    The tests run in the order of the file: each one continues from the schema, the data and the records that the
    tests before it left on the branch.
    """

    @pytest.fixture(scope="class")
    async def staged_serial(
        self, client: InfrahubClient, test_client: InfrahubTestClient, api_admin_token: str, card_ids: list[str]
    ) -> dict[str, Any]:
        """The staged change, with its impact as the staging calculated it, on a new branch."""
        await client.branch.create(branch_name=SERIAL_BRANCH)
        response = await stage(
            test_client=test_client,
            token=api_admin_token,
            branch_name=SERIAL_BRANCH,
            nodes=[CARD_WITH_MANDATORY_SERIAL_AND_ASSET_TAG],
        )
        assert response.status_code == 202
        return await read_one_staged(client=client, branch_name=SERIAL_BRANCH)

    @pytest.fixture(scope="class")
    async def serials_on_the_branch(
        self, client: InfrahubClient, card_ids: list[str], staged_serial: dict[str, Any]
    ) -> None:
        await set_serials(client=client, card_ids=card_ids, branch_name=SERIAL_BRANCH)

    async def test_apply_while_the_cards_have_no_serial_is_refused_and_the_change_stays_staged(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        workflow_local: HoldingWorkflowExecution,
        events: ForwardingInfrahubEvent,
        staged_serial: dict[str, Any],
    ) -> None:
        nbr_events_before = len(events.events)
        apply = await request_apply(
            client=client,
            workflow_local=workflow_local,
            branch_name=SERIAL_BRANCH,
            schema_change_id=staged_serial["id"],
        )

        with pytest.raises(StagedSchemaChangeNotAppliedError, match=exactly(MISSING_SERIAL_REFUSAL)):
            await workflow_local.run(apply)

        await verify_graph(db=db, kinds=VERIFIED_KINDS)
        schema_change = await read_schema_change(
            client=client, branch_name=SERIAL_BRANCH, schema_change_id=staged_serial["id"]
        )
        assert (schema_change["status"], schema_change["version"]) == ("STAGED", None)
        assert application_steps(schema_change) == [("NOT_REACHED", "APPLY", "REFUSED", MISSING_SERIAL_REFUSAL)]
        assert events.events[nbr_events_before:] == []
        card_schema = registry.schema.get(name=CARD_KIND, branch=SERIAL_BRANCH, duplicate=False)
        assert card_schema.get_attribute(name=SERIAL_ATTRIBUTE).optional is True
        assert attribute_names(CARD_KIND, branch_name=SERIAL_BRANCH) == ["name", SERIAL_ATTRIBUTE]

    @pytest.mark.usefixtures("serials_on_the_branch")
    async def test_apply_whose_migration_fails_rolls_back_the_schema_and_the_data_and_keeps_the_recalculated_impact(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        workflow_local: HoldingWorkflowExecution,
        events: ForwardingInfrahubEvent,
        staged_serial: dict[str, Any],
        fail_attribute_add_migration: Callable[[AttributeAddFailure], None],
    ) -> None:
        fail_attribute_add_migration(
            AttributeAddFailure(kind=CARD_KIND, error=APPLY_MIGRATION_FAILURE, after_writes=True)
        )
        branch = await registry.get_branch(db=db, branch=SERIAL_BRANCH)
        schema_summary_before = await read_schema_summary(
            test_client=test_client, token=api_admin_token, branch_name=SERIAL_BRANCH
        )
        stored_hash_before = (await registry.schema.load_schema_from_db(db=db, branch=branch)).get_hash()
        cards_before = await client.execute_graphql(query=CARDS_QUERY, branch_name=SERIAL_BRANCH)
        impact_before = (
            await read_schema_change(client=client, branch_name=SERIAL_BRANCH, schema_change_id=staged_serial["id"])
        )["impact"]
        nbr_events_before = len(events.events)
        apply = await request_apply(
            client=client,
            workflow_local=workflow_local,
            branch_name=SERIAL_BRANCH,
            schema_change_id=staged_serial["id"],
        )

        with pytest.raises(MigrationError, match=exactly(APPLY_MIGRATION_FAILURE)):
            await workflow_local.run(apply)

        await verify_graph(db=db, kinds=VERIFIED_KINDS)
        assert (
            await read_schema_summary(test_client=test_client, token=api_admin_token, branch_name=SERIAL_BRANCH)
            == schema_summary_before
        )
        assert (await registry.schema.load_schema_from_db(db=db, branch=branch)).get_hash() == stored_hash_before
        assert await client.execute_graphql(query=CARDS_QUERY, branch_name=SERIAL_BRANCH) == cards_before
        assert attribute_names(CARD_KIND, branch_name=SERIAL_BRANCH) == ["name", SERIAL_ATTRIBUTE]
        schema_change = await read_schema_change(
            client=client, branch_name=SERIAL_BRANCH, schema_change_id=staged_serial["id"]
        )
        assert (schema_change["status"], schema_change["version"]) == ("STAGED", None)
        assert application_steps(schema_change) == [
            ("NOT_REACHED", "APPLY", "REFUSED", MISSING_SERIAL_REFUSAL),
            ("FAILED", "APPLY", "FAILED", APPLY_MIGRATION_FAILURE),
        ]
        assert schema_change["impact"]["id"] != impact_before["id"]
        assert schema_change["impact"]["status"] == "DONE"
        assert schema_change["impact"]["steps"] == {"edges": [{"node": {"status": "PASSES"}}]}
        assert events.events[nbr_events_before:] == []

    @pytest.mark.usefixtures("serials_on_the_branch")
    async def test_apply_of_the_cards_with_a_serial_makes_the_change_the_next_applied_version_of_the_branch(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        workflow_local: HoldingWorkflowExecution,
        events: ForwardingInfrahubEvent,
        staged_serial: dict[str, Any],
    ) -> None:
        latest_before = await read_latest_applied(client=client, branch_name=registry.default_branch)
        calculated = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)
        nbr_events_before = len(events.events)
        apply = await request_apply(
            client=client,
            workflow_local=workflow_local,
            branch_name=SERIAL_BRANCH,
            schema_change_id=staged_serial["id"],
        )

        await workflow_local.run(apply)

        await verify_graph(db=db, kinds=VERIFIED_KINDS)
        schema_change = await read_schema_change(
            client=client, branch_name=SERIAL_BRANCH, schema_change_id=staged_serial["id"]
        )
        assert staged_serial["expected_version"] == latest_before["version"] + 1
        assert (
            schema_change["status"],
            schema_change["version"],
            schema_change["parent"],
            schema_change["impact"],
        ) == (
            "APPLIED",
            staged_serial["expected_version"],
            latest_before,
            None,
        )
        *_, applied_step = schema_change["steps"]["edges"]
        assert application_steps(schema_change) == [
            ("NOT_REACHED", "APPLY", "REFUSED", MISSING_SERIAL_REFUSAL),
            ("FAILED", "APPLY", "FAILED", APPLY_MIGRATION_FAILURE),
            ("APPLIED", "APPLY", "APPLIED", None),
        ]
        assert applied_step["node"]["at"] == schema_change["applied_at"]
        assert applied_step["node"]["application"]["at"] < schema_change["applied_at"]
        assert await read_staged(client=client, branch_name=SERIAL_BRANCH) == []
        impacts = build_schema_change_impact_repository(db=db)
        assert await impacts.get_impact(impact_id=calculated["impact"]["id"]) is None

        card_schema = registry.schema.get(name=CARD_KIND, branch=SERIAL_BRANCH, duplicate=False)
        assert card_schema.get_attribute(name=SERIAL_ATTRIBUTE).optional is False
        assert attribute_names(CARD_KIND, branch_name=SERIAL_BRANCH) == [ASSET_TAG_ATTRIBUTE, "name", SERIAL_ATTRIBUTE]
        assert planned_node_counts(calculated) == [
            ("attribute.optional.update", []),
            ("node.attribute.add", [(CARD_KIND, NBR_CARDS, 0)]),
        ]
        assert await applied_node_counts(db=db, schema_change_id=staged_serial["id"]) == [
            ("attribute.optional.update", CARD_KIND, 0),
            ("node.attribute.add", CARD_KIND, NBR_CARDS),
        ]
        assert await applied_migration_causes(db=db, schema_change_id=staged_serial["id"]) == [
            ("attribute.optional.update", [(0, SchemaOperationCause.STATED)]),
            ("node.attribute.add", [(1, SchemaOperationCause.STATED)]),
        ]

        schema_hash = (
            await read_schema_summary(test_client=test_client, token=api_admin_token, branch_name=SERIAL_BRANCH)
        )["main"]
        applied_event, updated_event = events.events[nbr_events_before:]
        assert isinstance(applied_event, SchemaChangeAppliedEvent)
        assert applied_event.get_payload() == {
            "branch_name": SERIAL_BRANCH,
            "schema_change_id": staged_serial["id"],
            "version": staged_serial["expected_version"],
            "schema_hash": schema_hash,
        }
        assert isinstance(updated_event, SchemaUpdatedEvent)
        assert (updated_event.branch_name, updated_event.schema_hash, updated_event.meta.parent) == (
            SERIAL_BRANCH,
            schema_hash,
            applied_event.meta.id,
        )

    @pytest.mark.usefixtures("serials_on_the_branch")
    async def test_apply_of_a_staged_attribute_removal_deletes_as_many_values_as_its_impact_counted(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        workflow_local: HoldingWorkflowExecution,
        staged_serial: dict[str, Any],
    ) -> None:
        response = await stage(
            test_client=test_client,
            token=api_admin_token,
            branch_name=SERIAL_BRANCH,
            nodes=[without_attribute(CARD_WITH_SERIAL, SERIAL_ATTRIBUTE)],
        )
        assert response.status_code == 202
        staged = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)
        cards = (await client.execute_graphql(query=CARDS_QUERY, branch_name=SERIAL_BRANCH))[CARD_KIND]["edges"]
        nbr_serials = len([card for card in cards if card["node"][SERIAL_ATTRIBUTE]["value"] is not None])
        apply = await request_apply(
            client=client, workflow_local=workflow_local, branch_name=SERIAL_BRANCH, schema_change_id=staged["id"]
        )

        await workflow_local.run(apply)

        await verify_graph(db=db, kinds=VERIFIED_KINDS)
        assert planned_node_counts(staged) == [("node.attribute.remove", [(CARD_KIND, NBR_CARDS, nbr_serials)])]
        assert nbr_serials == NBR_CARDS
        assert await applied_node_counts(db=db, schema_change_id=staged["id"]) == [
            ("node.attribute.remove", CARD_KIND, NBR_CARDS)
        ]
        schema_change = await read_schema_change(
            client=client, branch_name=SERIAL_BRANCH, schema_change_id=staged["id"]
        )
        assert (schema_change["status"], schema_change["version"], schema_change["parent"]) == (
            "APPLIED",
            staged_serial["expected_version"] + 1,
            {"id": staged_serial["id"], "version": staged_serial["expected_version"]},
        )
        assert staged["expected_version"] == schema_change["version"]
        assert attribute_names(CARD_KIND, branch_name=SERIAL_BRANCH) == [ASSET_TAG_ATTRIBUTE, "name"]

    @pytest.mark.usefixtures("serials_on_the_branch")
    async def test_staged_schema_read_before_an_apply_is_the_schema_read_after_it_and_leaves_the_cache_with_the_apply(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        workflow_local: HoldingWorkflowExecution,
    ) -> None:
        response = await stage(
            test_client=test_client,
            token=api_admin_token,
            branch_name=SERIAL_BRANCH,
            nodes=[CARD_WITH_SERIAL_LABEL, RACK_WITHOUT_SLOTS],
        )
        assert response.status_code == 202
        staged = await read_one_staged(client=client, branch_name=SERIAL_BRANCH)
        headers = {"X-INFRAHUB-KEY": api_admin_token}
        staged_schema = await test_client.get(f"/api/schema?branch={SERIAL_BRANCH}&staged=true", headers=headers)
        assert staged_schema.status_code == 200
        cached_before_the_apply = get_staged_schema_cache().get(branch=SERIAL_BRANCH)
        apply = await request_apply(
            client=client, workflow_local=workflow_local, branch_name=SERIAL_BRANCH, schema_change_id=staged["id"]
        )

        await workflow_local.run(apply)

        await verify_graph(db=db, kinds=VERIFIED_KINDS)
        assert cached_before_the_apply is not None
        assert get_staged_schema_cache().get(branch=SERIAL_BRANCH) is None
        applied_schema = await test_client.get(f"/api/schema?branch={SERIAL_BRANCH}", headers=headers)
        assert applied_schema.status_code == 200
        assert applied_schema.json() == with_the_id_that_the_store_gave(
            staged_schema=staged_schema.json(),
            applied_schema=applied_schema.json(),
            kind=CARD_KIND,
            attribute_name=SERIAL_ATTRIBUTE,
        )
        rack = registry.schema.get(name=RACK_KIND, branch=SERIAL_BRANCH, duplicate=False)
        assert "slots" not in rack.relationship_names
        card_schema = registry.schema.get(name=CARD_KIND, branch=SERIAL_BRANCH, duplicate=False)
        assert card_schema.get_attribute(name=SERIAL_ATTRIBUTE).label == SERIAL_LABEL
