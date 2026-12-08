from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, replace
from operator import itemgetter
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.exceptions import GraphQLError

from infrahub.core.branch import Branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, SchemaRoot
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_HISTORY_MAX_LIMIT,
    SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_STEPS_MAX_LIMIT,
    SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT,
)
from infrahub.core.schema_change.factory import build_schema_change_history_reader
from infrahub.core.timestamp import Timestamp
from tests.helpers.schema import RACK_SCHEMA
from tests.helpers.schema.rack import CARD, SLOT
from tests.helpers.schema_change import ApplicationWithMigrations, read_applications_with_migrations
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub_sdk import InfrahubClient

    from infrahub.core.branch.enums import BranchStatus
    from infrahub.core.schema_change.history_reader import SchemaChangeHistoryPage, SchemaOperationPage
    from infrahub.database import InfrahubDatabase

SCHEMA_CHANGE_BRANCH = "schema-change-history"
SCHEMA_FILE_VERSION = "1.0"

RACK_KIND = "TestingRack"
SLOT_KIND = "TestingSlot"
POWER_SLOT_KIND = "TestingPowerSlot"
CARD_KIND = "TestingCard"

SERIAL_ATTRIBUTE = "serial"
SERIAL_LABEL = "Serial number"
POSITION_ATTRIBUTE = "position"
HEIGHT_ATTRIBUTE = "height"
SHARED_CARD_NAME = "line-card"
"""The name of both cards, so that making the name unique fails on the data."""

INVALID_HUMAN_FRIENDLY_ID = "name__value__serial__value"


@dataclass(frozen=True)
class SchemaChangeDataset:
    branch_name: str
    rack_id: str
    slot_ids: list[str]
    card_ids: list[str]


@dataclass(frozen=True)
class SchemaChangeHistorySnapshot:
    """Every record of the schema changes of one branch, read in pages large enough to hold them all.

    The entries of `page` are in the order the schema changes were created, the oldest first.
    """

    page: SchemaChangeHistoryPage
    operations: dict[str, SchemaOperationPage]
    applications: dict[str, list[ApplicationWithMigrations]]

    @property
    def schema_change_ids(self) -> list[str]:
        return [str(entry.schema_change.uuid) for entry in self.page.entries]


async def read_schema_change_history(db: InfrahubDatabase, branch: str) -> SchemaChangeHistorySnapshot:
    reader = build_schema_change_history_reader(db=db)
    newest_first = await reader.list_schema_changes(branch=branch, limit=SCHEMA_CHANGE_HISTORY_MAX_LIMIT, offset=0)
    page = replace(
        newest_first,
        entries=sorted(
            newest_first.entries, key=lambda entry: (entry.schema_change.created_at, str(entry.schema_change.uuid))
        ),
    )
    schema_change_ids = [str(entry.schema_change.uuid) for entry in page.entries]
    operations = await reader.list_operations(
        schema_change_ids=schema_change_ids, limit=SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT, offset=0
    )
    applications = await read_applications_with_migrations(db=db, schema_change_ids=schema_change_ids)
    return SchemaChangeHistorySnapshot(page=page, operations=operations, applications=applications)


SCHEMA_VERTEX_KINDS = ["SchemaNode", "SchemaGeneric", "SchemaAttribute", "SchemaRelationship"]


def kind_with(name: str, *attributes: dict[str, Any], namespace: str = "Testing") -> dict[str, Any]:
    """Return a definition that names a kind and these attributes only; a load leaves the rest of the kind as it is."""
    return {"name": name, "namespace": namespace, "attributes": [deepcopy(attribute) for attribute in attributes]}


def with_attribute(definition: dict[str, Any], /, **attribute: Any) -> dict[str, Any]:
    """Return a copy of the definition of a kind with one more attribute."""
    changed = deepcopy(definition)
    changed["attributes"].append(attribute)
    return changed


def with_attribute_property(definition: dict[str, Any], attribute_name: str, /, **properties: Any) -> dict[str, Any]:
    """Return a copy of the definition of a kind with other values for properties of one attribute."""
    changed = deepcopy(definition)
    [attribute] = [attribute for attribute in changed["attributes"] if attribute["name"] == attribute_name]
    attribute.update(properties)
    return changed


def with_renamed_attribute(definition: dict[str, Any], *, branch_name: str, name: str, new_name: str) -> dict[str, Any]:
    """Return a copy of the definition of a kind with another name for one attribute, found by the ID that the schema of the branch gives it."""
    stored = registry.schema.get(
        name=f"{definition['namespace']}{definition['name']}", branch=branch_name, duplicate=False
    )
    return with_attribute_property(definition, name, id=stored.get_attribute(name=name).id, name=new_name)


def without_attribute(definition: dict[str, Any], name: str) -> dict[str, Any]:
    """Return a copy of the definition of a kind that removes one attribute."""
    return with_attribute_property(definition, name, state="absent")


def with_relationship(definition: dict[str, Any], /, **relationship: Any) -> dict[str, Any]:
    """Return a copy of the definition of a kind with one more relationship."""
    changed = deepcopy(definition)
    changed.setdefault("relationships", []).append(relationship)
    return changed


def with_renamed_relationship(
    definition: dict[str, Any], *, branch_name: str, name: str, new_name: str
) -> dict[str, Any]:
    """Return a copy of the definition of a kind with another name for one relationship, found by the ID that the schema of the branch gives it."""
    stored = registry.schema.get(
        name=f"{definition['namespace']}{definition['name']}", branch=branch_name, duplicate=False
    )
    changed = deepcopy(definition)
    [relationship] = [relationship for relationship in changed["relationships"] if relationship["name"] == name]
    relationship.update(id=stored.get_relationship(name=name).id, name=new_name)
    return changed


def without_relationship(definition: dict[str, Any], name: str) -> dict[str, Any]:
    """Return a copy of the definition of a kind that removes one relationship."""
    changed = deepcopy(definition)
    [relationship] = [relationship for relationship in changed["relationships"] if relationship["name"] == name]
    relationship["state"] = "absent"
    return changed


async def load_kinds(
    client: InfrahubClient, *nodes: dict[str, Any], branch_name: str, generics: Sequence[dict[str, Any]] = ()
) -> None:
    """Load one schema file that holds these definitions on a branch, which must change the schema of the branch."""
    schema_file = {"version": SCHEMA_FILE_VERSION, "generics": deepcopy(list(generics)), "nodes": deepcopy(list(nodes))}
    response = await client.schema.load(schemas=[schema_file], branch=branch_name)
    assert response.errors == {}, response.errors
    assert response.schema_updated


def attribute_names(kind: str, *, branch_name: str | None = None) -> list[str]:
    """Return the attributes of a kind in the schema that the registry holds for a branch, the default branch when none is given."""
    schema = registry.schema.get(name=kind, branch=branch_name or registry.default_branch, duplicate=False)
    return sorted(schema.attribute_names)


def relationship_names(kind: str, *, branch_name: str | None = None) -> list[str]:
    """Return the relationships of a kind in the schema that the registry holds for a branch, the default branch when none is given."""
    schema = registry.schema.get(name=kind, branch=branch_name or registry.default_branch, duplicate=False)
    return sorted(schema.relationship_names)


async def stored_relationship_identifiers(db: InfrahubDatabase, kind: str, name: str) -> list[str]:
    """Return the identifier of each relationship of this name that the database stores for a kind on the default branch."""
    schema = registry.schema.get(name=kind, branch=registry.default_branch, duplicate=False)
    vertices = await NodeManager.query(
        db=db,
        schema="SchemaRelationship",
        branch=registry.default_branch,
        filters={"name__value": name, "node__name__value": schema.name, "node__namespace__value": schema.namespace},
    )
    return sorted(str(vertex.get_attribute("identifier").value) for vertex in vertices)


async def stored_attribute_names(db: InfrahubDatabase, kind: str) -> list[str]:
    """Return the attributes of a kind as the database stores them for the default branch."""
    default_branch = registry.get_branch_from_registry(branch=registry.default_branch)
    stored_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    return sorted(stored_schema.get(name=kind, duplicate=False).attribute_names)


async def attribute_values(db: InfrahubDatabase, kind: str, *, key: str = "name") -> dict[str, dict[str, Any]]:
    """Return the value of every other attribute of every node of a kind on the default branch, by the value of `key`."""
    nodes = await NodeManager.query(db=db, schema=kind, branch=registry.default_branch)
    return {
        str(node.get_attribute(key).value): {
            name: node.get_attribute(name).value for name in node.get_schema().attribute_names if name != key
        }
        for node in nodes
    }


async def create_node(client: InfrahubClient, kind: str, *, branch_name: str | None = None, **data: Any) -> str:
    """Create a node through the API with the schema that the branch has now, and return its ID."""
    branch = branch_name or registry.default_branch
    await client.schema.get(kind=kind, branch=branch, refresh=True)
    node = await client.create(kind=kind, branch=branch, **data)
    await node.save()
    return node.id


async def merge_refusal(client: InfrahubClient, branch_name: str) -> list[str]:
    """Merge a branch through the `BranchMerge` mutation, and return the messages of the errors that it returns.

    Raises:
        AssertionError: When the merge succeeds.

    """
    try:
        await client.branch.merge(branch_name=branch_name)
    except GraphQLError as refusal:
        return [error["message"] for error in refusal.errors]
    raise AssertionError(f"The merge of the branch {branch_name} succeeded")


async def stored_branch_status(db: InfrahubDatabase, branch_name: str) -> BranchStatus:
    async with db.start_session() as session:
        return (await Branch.get_by_name(db=session, name=branch_name)).status


async def store_default_branch_schema(db: InfrahubDatabase) -> None:
    """Store the schema that the registry holds for the default branch, as an instance does when it first starts.

    The test application keeps the core schema in memory only, and a merge that is rolled back sets the schema of
    the default branch from the database.
    """
    default_branch = registry.get_branch_from_registry(branch=registry.default_branch)
    schema = registry.schema.get_schema_branch(name=default_branch.name)
    await registry.schema.load_schema_to_db(schema=schema, db=db, branch=default_branch, at=Timestamp())
    default_branch.update_schema_hash()
    await default_branch.save(db=db)


MERGE_APPLICATIONS_QUERY = f"""
query {{
  InfrahubSchemaChange(limit: {SCHEMA_CHANGE_HISTORY_MAX_LIMIT}) {{
    edges {{
      node {{
        id
        operations(limit: {SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT}) {{
          edges {{ node {{ position operation_type kind element_name property_name }} }}
        }}
        steps(limit: {SCHEMA_CHANGE_STEPS_MAX_LIMIT}) {{
          edges {{
            node {{
              id
              position
              direction
              status
              summary
              schema_change {{ id name branch }}
              left_out_operations {{
                reason
                operation {{ position operation_type kind element_name property_name }}
              }}
              migrations(limit: {SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT}) {{
                edges {{ node {{ id migration_name path status }} }}
              }}
              validations {{ count }}
              application {{
                id
                type
                status
                branch
                source_branch
                error
                final_validations(limit: {SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT}) {{
                  edges {{ node {{ constraint_name path result failing_nodes {{ total }} }} }}
                }}
              }}
            }}
          }}
        }}
      }}
    }}
  }}
}}
"""


@dataclass(frozen=True)
class MergeMigration:
    name: str
    path: str
    nbr_nodes: int | None
    """The number of nodes that the migration changed; `None` for a migration that did not end."""

    status: str = "APPLIED"


@dataclass(frozen=True)
class MergeValidation:
    constraint_name: str
    path: str
    result: str = "PASSED"
    nbr_failing_nodes: int = 0


@dataclass(frozen=True)
class MergeStep:
    """One step of the application of a merge, with every operation of its schema change either applied or left out."""

    direction: str
    status: str
    schema_change: str
    """The branch and the name of the schema change of the step, as `<branch>:<name>`."""

    operations: list[str] = field(default_factory=list)
    """Each operation that the step applies, as `<TYPE> <kind>[.<element>][.<property>]`, in the order of position."""

    left_out: list[tuple[str, str]] = field(default_factory=list)
    """Each operation that the step does not apply, written as in `operations`, with its reason."""

    migrations: list[MergeMigration] = field(default_factory=list)


@dataclass(frozen=True)
class MergeApplication:
    status: str
    steps: list[MergeStep]
    final_validations: list[MergeValidation] = field(default_factory=list)
    """In the order of the constraint name, then of the path."""

    error: str | None = None


def _describe_operation(operation: dict[str, Any]) -> str:
    names = [operation["kind"], operation["element_name"], operation["property_name"]]
    return f"{operation['operation_type']} {'.'.join(name for name in names if name is not None)}"


async def read_merge_application(
    *, client: InfrahubClient, db: InfrahubDatabase, source_branch: str
) -> MergeApplication:
    """Return the one application of the merges of a branch, as the steps of the schema changes of both branches list it.

    The steps are read through the `InfrahubSchemaChange` query on the default branch and on the merged branch,
    because a step is listed under the schema change that it applied. The number of nodes of each migration is read
    from its stored record, which the query does not return.

    Raises:
        AssertionError: When the steps do not list exactly one merge of the branch, list it with different content,
            or do not hold every position of it once.

    """
    schema_changes: dict[str, dict[str, Any]] = {}
    for branch_name in (registry.default_branch, source_branch):
        result = await client.execute_graphql(query=MERGE_APPLICATIONS_QUERY, branch_name=branch_name)
        for edge in result["InfrahubSchemaChange"]["edges"]:
            schema_changes[edge["node"]["id"]] = edge["node"]

    applications: dict[str, dict[str, Any]] = {}
    steps_by_id: dict[str, dict[str, Any]] = {}
    for schema_change in schema_changes.values():
        for edge in schema_change["steps"]["edges"]:
            application = edge["node"]["application"]
            if application["type"] != "MERGE" or application["source_branch"] != source_branch:
                continue
            assert applications.setdefault(application["id"], application) == application
            assert steps_by_id.setdefault(edge["node"]["id"], edge["node"]) == edge["node"]
    assert len(applications) == 1, f"{len(applications)} merge applications of the branch {source_branch} are listed"
    [application] = applications.values()
    assert application["branch"] == registry.default_branch

    step_nodes = sorted(steps_by_id.values(), key=itemgetter("position"))
    assert [step["position"] for step in step_nodes] == list(range(len(step_nodes)))
    migration_pages = await build_schema_change_history_reader(db=db).list_migrations(
        step_ids=[step["id"] for step in step_nodes], limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT, offset=0
    )
    nbr_nodes_by_migration = {
        migration.uuid: migration.nbr_migrations_executed
        for page in migration_pages.values()
        for migration in page.migrations
    }

    steps: list[MergeStep] = []
    for step in step_nodes:
        assert step["validations"]["count"] == 0
        applied_schema_change = step["schema_change"]
        left_out_positions = {left_out["operation"]["position"] for left_out in step["left_out_operations"]}
        stored_operations = [
            edge["node"] for edge in schema_changes[applied_schema_change["id"]]["operations"]["edges"]
        ]
        is_copy_on_default_branch = (
            step["direction"] == "BRANCH_ON_DEFAULT" and applied_schema_change["branch"] == application["branch"]
        )
        if not is_copy_on_default_branch:
            stored_operations = [
                operation for operation in stored_operations if operation["position"] not in left_out_positions
            ]
        steps.append(
            MergeStep(
                direction=step["direction"],
                status=step["status"],
                schema_change=f"{applied_schema_change['branch']}:{applied_schema_change['name']}",
                operations=[_describe_operation(operation) for operation in stored_operations],
                left_out=[
                    (_describe_operation(left_out["operation"]), left_out["reason"])
                    for left_out in step["left_out_operations"]
                ],
                migrations=[
                    MergeMigration(
                        name=edge["node"]["migration_name"],
                        path=edge["node"]["path"],
                        nbr_nodes=nbr_nodes_by_migration[edge["node"]["id"]],
                        status=edge["node"]["status"],
                    )
                    for edge in step["migrations"]["edges"]
                ],
            )
        )

    return MergeApplication(
        status=application["status"],
        steps=steps,
        final_validations=sorted(
            (
                MergeValidation(
                    constraint_name=edge["node"]["constraint_name"],
                    path=edge["node"]["path"],
                    result=edge["node"]["result"],
                    nbr_failing_nodes=edge["node"]["failing_nodes"]["total"],
                )
                for edge in application["final_validations"]["edges"]
            ),
            key=lambda validation: (validation.constraint_name, validation.path),
        ),
        error=application["error"],
    )


def _schema_file(schema_root: SchemaRoot) -> dict[str, Any]:
    schema_root.version = SCHEMA_FILE_VERSION
    return schema_root.model_dump(exclude_unset=True)


class TestSchemaChangeBase(TestInfrahubApp):
    """Loads the rack schema on main, creates two power slots with a card each in a rack, then creates a branch."""

    @pytest.fixture(scope="class")
    def schema_base(self) -> dict[str, Any]:
        return _schema_file(RACK_SCHEMA.duplicate())

    @pytest.fixture(scope="class")
    def schema_card_serial(self) -> dict[str, Any]:
        """Add an optional attribute to the card."""
        card = CARD.duplicate()
        card.attributes.append(AttributeSchema(name=SERIAL_ATTRIBUTE, kind="Text", optional=True))
        return _schema_file(SchemaRoot(nodes=[card]))

    @pytest.fixture(scope="class")
    def schema_card_serial_label(self) -> dict[str, Any]:
        """Change only the label of the attribute that the file before added."""
        card = CARD.duplicate()
        card.attributes.append(AttributeSchema(name=SERIAL_ATTRIBUTE, kind="Text", optional=True, label=SERIAL_LABEL))
        return _schema_file(SchemaRoot(nodes=[card]))

    @pytest.fixture(scope="class")
    def schema_card_unique_name(self) -> dict[str, Any]:
        """Make the name of the card unique, which the two cards of the data set share."""
        card = CARD.duplicate()
        card.get_attribute(name="name").unique = True
        card.attributes.append(AttributeSchema(name=SERIAL_ATTRIBUTE, kind="Text", optional=True, label=SERIAL_LABEL))
        return _schema_file(SchemaRoot(nodes=[card]))

    @pytest.fixture(scope="class")
    def schema_card_unique_serial(self) -> dict[str, Any]:
        """Make the serial of the card unique, and keep the label that an earlier file set."""
        card = CARD.duplicate()
        card.attributes.append(
            AttributeSchema(name=SERIAL_ATTRIBUTE, kind="Text", optional=True, label=SERIAL_LABEL, unique=True)
        )
        return _schema_file(SchemaRoot(nodes=[card]))

    @pytest.fixture(scope="class")
    def schema_card_invalid_human_friendly_id(self) -> dict[str, Any]:
        card = CARD.duplicate()
        card.human_friendly_id = [INVALID_HUMAN_FRIENDLY_ID]
        card.attributes.append(AttributeSchema(name=SERIAL_ATTRIBUTE, kind="Text", optional=True, label=SERIAL_LABEL))
        return _schema_file(SchemaRoot(nodes=[card]))

    @pytest.fixture(scope="class")
    def schema_slot_position(self) -> dict[str, Any]:
        """Add an optional attribute to the generic that the power slot inherits."""
        slot = SLOT.duplicate()
        slot.attributes.append(AttributeSchema(name=POSITION_ATTRIBUTE, kind="Number", optional=True))
        return _schema_file(SchemaRoot(generics=[slot]))

    @pytest.fixture(scope="class")
    def schema_slot_height(self) -> dict[str, Any]:
        """Add a second optional attribute to the generic that the power slot inherits."""
        slot = SLOT.duplicate()
        slot.attributes.append(AttributeSchema(name=POSITION_ATTRIBUTE, kind="Number", optional=True))
        slot.attributes.append(AttributeSchema(name=HEIGHT_ATTRIBUTE, kind="Number", optional=True))
        return _schema_file(SchemaRoot(generics=[slot]))

    @pytest.fixture(scope="class")
    async def schema_change_dataset(
        self, initialize_registry: None, client: InfrahubClient, schema_base: dict[str, Any]
    ) -> SchemaChangeDataset:
        response = await client.schema.load(schemas=[schema_base])
        assert response.errors == {}

        cards = []
        for _ in range(2):
            card = await client.create(kind=CARD_KIND, name=SHARED_CARD_NAME)
            await card.save()
            cards.append(card)

        slots = []
        for position, card in enumerate(cards, start=1):
            slot = await client.create(kind=POWER_SLOT_KIND, name=f"slot-{position}", card=card)
            await slot.save()
            slots.append(slot)

        rack = await client.create(kind=RACK_KIND, name="rack-1", slots=slots)
        await rack.save()

        branch = await client.branch.create(branch_name=SCHEMA_CHANGE_BRANCH)

        return SchemaChangeDataset(
            branch_name=branch.name,
            rack_id=rack.id,
            slot_ids=[slot.id for slot in slots],
            card_ids=[card.id for card in cards],
        )
