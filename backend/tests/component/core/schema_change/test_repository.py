from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.schema_change.enums import (
    SchemaChangeEdgeType,
    SchemaChangeMigrationStatus,
    SchemaChangeSource,
    SchemaChangeStatus,
    SchemaOperationNodeType,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import build_schema_change_history_reader, build_schema_change_repository
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.repository import AppliedSchemaChangeVersion
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import QueryError
from tests.component.core.schema_change.helpers import read_load_step_id, read_schema_change_records
from tests.helpers.schema_change import (
    BranchHistorySeed,
    MigrationSeed,
    attribute_migration,
    build_seeded_operations,
    count_schema_change_record_edges_to_root,
    count_schema_change_records,
    count_schema_operation_migration_links,
    derived_cause,
    read_applications_with_migrations,
    read_branch_schema_change_records,
    seed_schema_change_history,
    stated_cause,
)

if TYPE_CHECKING:
    from infrahub.core.models import SchemaItemCause
    from infrahub.database import InfrahubDatabase
    from tests.component.core.schema_change.helpers import StoredRecord

BRANCH_NAME = "main"
OTHER_BRANCH_NAME = "other-branch"
MISSING_STEP_ID = "5c8e1f2d-7a3b-4e96-8d10-b2f4a6c9e357"
FAILURE_ERROR = "The migration attribute.kind.update failed on 3 nodes"
MIGRATION_ERROR = "Unable to convert the value of 2 nodes"
EDGE_PROPERTIES_OF_BRANCH_AWARE_GRAPH = frozenset({"branch", "from", "to", "status"})
NBR_LINKED_OPERATIONS = 3
NBR_OPERATIONS_OF_EARLIER_SCHEMA_CHANGE = 8
"""More operations than the schema change under test, so a cause matched outside its schema change would find one."""


async def _read_record_edges(db: InfrahubDatabase) -> list[tuple[str, str, str, list[str]]]:
    """Return each edge between two records as its type, the labels of both ends and its property names."""
    results = await db.execute_query(
        query="""
        MATCH (source)-[edge]->(destination)
        WHERE type(edge) IN $edge_types
        RETURN type(edge) AS edge_type, labels(source)[0] AS source_label,
            labels(destination)[0] AS destination_label, keys(edge) AS edge_keys
        """,
        params={"edge_types": [edge_type.value for edge_type in SchemaChangeEdgeType]},
        name="test_schema_change_record_edges",
    )
    return sorted(
        (
            str(result.get("edge_type")),
            str(result.get("source_label")),
            str(result.get("destination_label")),
            sorted(result.get("edge_keys")),
        )
        for result in results
    )


async def _read_edges_of_schema_change(db: InfrahubDatabase, schema_change_id: str) -> list[tuple[str, str, str]]:
    """Return each edge that leaves a schema change, as its type, the label of its end and what identifies that end."""
    results = await db.execute_query(
        query="""
        MATCH (:SchemaChange {uuid: $schema_change_id})-[edge]->(destination)
        RETURN type(edge) AS edge_type, labels(destination)[0] AS destination_label,
            coalesce(toString(destination.position), destination.uuid) AS destination_identifier
        """,
        params={"schema_change_id": schema_change_id},
        name="test_schema_change_edges_of_one",
    )
    return sorted(
        (
            str(result.get("edge_type")),
            str(result.get("destination_label")),
            str(result.get("destination_identifier")),
        )
        for result in results
    )


async def test_create_schema_change_stores_operations_in_order_and_links_the_records(
    db: InfrahubDatabase, empty_database: None
) -> None:
    history = await seed_schema_change_history(
        db=db, branches=[BranchHistorySeed(branch=BRANCH_NAME, changes=[SchemaChangeStatus.APPLIED])]
    )
    parent_id = history.schema_changes[0].id
    operations = [
        SchemaOperation(
            operation_type=SchemaOperationType.NODE_ADD,
            kind="TestBoat",
            node_type=SchemaOperationNodeType.NODE,
            value={"name": "Boat", "namespace": "Test"},
        ),
        SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_REMOVE,
            kind="TestCar",
            section=SchemaOperationSection.ATTRIBUTES,
            element_name="color",
        ),
        SchemaOperation(
            operation_type=SchemaOperationType.NODE_PROPERTY,
            kind="TestCar",
            property_name="generate_profile",
            value=False,
            previous_value=True,
        ),
    ]
    repository = build_schema_change_repository(db=db)
    at = Timestamp()

    created = await repository.create_schema_change(
        branch=BRANCH_NAME, operations=operations, at=at, user_id=SYSTEM_USER_ID, source=SchemaChangeSource.USER
    )
    await repository.create_migration_records(step_id=created.step_id, migrations=[attribute_migration()])
    applied = await repository.mark_applied(
        schema_change_id=created.schema_change_id,
        step_id=created.step_id,
        version=2,
        parent_id=parent_id,
        applied_at=at,
        user_id=SYSTEM_USER_ID,
    )

    assert applied is True

    reader = build_schema_change_history_reader(db=db)
    pages = await reader.list_operations(schema_change_ids=[created.schema_change_id], limit=10, offset=0)
    page = pages[created.schema_change_id]
    assert page.count == 3
    assert [(stored.position, stored.operation) for stored in page.operations] == [
        (0, operations[0]),
        (1, operations[1]),
        (2, operations[2]),
    ]
    assert await _read_edges_of_schema_change(db=db, schema_change_id=created.schema_change_id) == sorted(
        [
            (SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value, "SchemaChangeOperation", "0"),
            (SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value, "SchemaChangeOperation", "1"),
            (SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value, "SchemaChangeOperation", "2"),
            ("SCHEMA_CHANGE_HAS_STEP", "SchemaChangeStep", "0"),
            (SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_PARENT.value, "SchemaChange", parent_id),
        ]
    )
    records = await read_schema_change_records(db=db)
    assert records[created.schema_change_id].peers("SCHEMA_CHANGE_HAS_STEP") == [created.step_id]
    assert records[created.application_id].peers("SCHEMA_APPLICATION_HAS_STEP") == [created.step_id]
    assert [
        _position(records[migration_id]) for migration_id in records[created.step_id].peers("SCHEMA_STEP_HAS_MIGRATION")
    ] == [0]
    assert {
        record_id: records[record_id].properties["status"]
        for record_id in (created.schema_change_id, created.application_id, created.step_id)
    } == {created.schema_change_id: "applied", created.application_id: "applied", created.step_id: "applied"}
    applications = await read_applications_with_migrations(db=db, schema_change_ids=[created.schema_change_id])
    assert [str(record.application.uuid) for record in applications[created.schema_change_id]] == [
        created.application_id
    ]
    assert [migration.position for migration in applications[created.schema_change_id][0].migrations] == [0]


async def test_edges_between_records_have_no_branch_property_and_no_record_is_linked_to_the_root(
    db: InfrahubDatabase, empty_database: None
) -> None:
    await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(
                branch=BRANCH_NAME,
                changes=[SchemaChangeStatus.APPLIED, SchemaChangeStatus.APPLIED],
                nbr_operations=2,
                migrations=[MigrationSeed(migration=attribute_migration(causes=[derived_cause(position=1)]))],
            )
        ],
    )

    edges = await _read_record_edges(db=db)

    assert [(edge_type, source, destination) for edge_type, source, destination, _ in edges] == sorted(
        [
            (
                SchemaChangeEdgeType.SCHEMA_OPERATION_CAUSED_MIGRATION.value,
                "SchemaChangeOperation",
                "SchemaChangeMigration",
            ),
            (
                SchemaChangeEdgeType.SCHEMA_OPERATION_CAUSED_MIGRATION.value,
                "SchemaChangeOperation",
                "SchemaChangeMigration",
            ),
            (SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value, "SchemaChange", "SchemaChangeOperation"),
            (SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value, "SchemaChange", "SchemaChangeOperation"),
            (SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value, "SchemaChange", "SchemaChangeOperation"),
            (SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value, "SchemaChange", "SchemaChangeOperation"),
            ("SCHEMA_CHANGE_HAS_STEP", "SchemaChange", "SchemaChangeStep"),
            ("SCHEMA_CHANGE_HAS_STEP", "SchemaChange", "SchemaChangeStep"),
            ("SCHEMA_APPLICATION_HAS_STEP", "SchemaChangeApplication", "SchemaChangeStep"),
            ("SCHEMA_APPLICATION_HAS_STEP", "SchemaChangeApplication", "SchemaChangeStep"),
            (SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_PARENT.value, "SchemaChange", "SchemaChange"),
            ("SCHEMA_STEP_HAS_MIGRATION", "SchemaChangeStep", "SchemaChangeMigration"),
            ("SCHEMA_STEP_HAS_MIGRATION", "SchemaChangeStep", "SchemaChangeMigration"),
        ]
    )
    assert [
        (edge_type, sorted(EDGE_PROPERTIES_OF_BRANCH_AWARE_GRAPH.intersection(keys)))
        for edge_type, _, _, keys in edges
        if EDGE_PROPERTIES_OF_BRANCH_AWARE_GRAPH.intersection(keys)
    ] == []
    assert [(edge_type, keys) for edge_type, _, _, keys in edges if keys] == [
        (SchemaChangeEdgeType.SCHEMA_OPERATION_CAUSED_MIGRATION.value, ["cause"]),
        (SchemaChangeEdgeType.SCHEMA_OPERATION_CAUSED_MIGRATION.value, ["cause"]),
    ]
    assert await count_schema_change_record_edges_to_root(db=db) == 0


async def _read_stored_properties(db: InfrahubDatabase, schema_change_id: str) -> dict[str, dict[str, object]]:
    """Return the properties of a schema change and of each record under it, without the uuid and the timestamps."""
    results = await db.execute_query(
        query="""
        MATCH (schema_change:SchemaChange {uuid: $schema_change_id})
        MATCH (schema_change)-[:SCHEMA_CHANGE_HAS_OPERATION]->(operation:SchemaChangeOperation)
        MATCH (schema_change)-[:SCHEMA_CHANGE_HAS_STEP]->(step:SchemaChangeStep)
        MATCH (application:SchemaChangeApplication)-[:SCHEMA_APPLICATION_HAS_STEP]->(step)
        MATCH (step)-[:SCHEMA_STEP_HAS_MIGRATION]->(migration:SchemaChangeMigration)
        RETURN properties(schema_change) AS schema_change, properties(operation) AS operation,
            properties(application) AS application, properties(step) AS step, properties(migration) AS migration
        """,
        params={"schema_change_id": schema_change_id},
        name="test_schema_change_stored_properties",
    )
    (result,) = results
    ignored = {"uuid", "created_at", "updated_at", "at"}
    return {
        record: {key: value for key, value in dict(result.get(record)).items() if key not in ignored}
        for record in ("schema_change", "operation", "application", "step", "migration")
    }


async def test_fields_that_are_not_set_are_missing_properties_and_the_text_null_is_kept(
    db: InfrahubDatabase, empty_database: None
) -> None:
    operation = SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_PROPERTY,
        kind="TestCar",
        section=SchemaOperationSection.ATTRIBUTES,
        element_name="NULL",
        property_name="description",
        value="NULL",
    )
    repository = build_schema_change_repository(db=db)
    created = await repository.create_schema_change(
        branch=BRANCH_NAME,
        operations=[operation],
        at=Timestamp(),
        user_id=SYSTEM_USER_ID,
        source=SchemaChangeSource.USER,
    )
    await repository.create_migration_records(
        step_id=created.step_id,
        migrations=[attribute_migration(migration_name="node.attribute.add", field_name="color")],
    )

    assert await _read_stored_properties(db=db, schema_change_id=created.schema_change_id) == {
        "schema_change": {
            "branch": BRANCH_NAME,
            "status": "running",
            "source": "user",
            "summary": "testcar_NULL_update",
            "format_version": 1,
            "created_by": SYSTEM_USER_ID,
            "updated_by": SYSTEM_USER_ID,
        },
        "operation": {
            "position": 0,
            "operation_type": "element_property",
            "kind": "TestCar",
            "section": "attributes",
            "element_name": "NULL",
            "property_name": "description",
            "value": '"NULL"',
            "created_by": SYSTEM_USER_ID,
        },
        "application": {
            "branch": BRANCH_NAME,
            "application_type": "load",
            "status": "running",
            "created_by": SYSTEM_USER_ID,
            "updated_by": SYSTEM_USER_ID,
        },
        "step": {
            "position": 0,
            "direction": "direct",
            "status": "running",
            "summary": "testcar_NULL_update",
            "source_schema_change_id": created.schema_change_id,
            "left_out_operations": "[]",
        },
        "migration": {
            "position": 0,
            "migration_name": "node.attribute.add",
            "path_type": "attribute",
            "schema_kind": "TestCar",
            "field_name": "color",
            "status": "waiting",
            "errors": [],
        },
    }
    pages = await build_schema_change_history_reader(db=db).list_operations(
        schema_change_ids=[created.schema_change_id], limit=10, offset=0
    )
    assert [stored.operation for stored in pages[created.schema_change_id].operations] == [operation]


async def test_create_schema_change_stores_the_core_schema_update_source(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)

    created = await repository.create_schema_change(
        branch=BRANCH_NAME,
        operations=build_seeded_operations(nbr_operations=1),
        at=Timestamp(),
        user_id=SYSTEM_USER_ID,
        source=SchemaChangeSource.CORE_SCHEMA_UPDATE,
    )

    records = await read_branch_schema_change_records(db=db, branch=BRANCH_NAME)
    assert records[created.schema_change_id].properties["source"] == "core_schema_update"


async def test_records_of_a_new_schema_change_are_created_at_the_timestamp_of_its_application(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)
    at = Timestamp("2026-03-01T09:30:00.000000Z")

    created = await repository.create_schema_change(
        branch=BRANCH_NAME,
        operations=build_seeded_operations(nbr_operations=2),
        at=at,
        user_id=SYSTEM_USER_ID,
        source=SchemaChangeSource.USER,
    )

    records = await read_schema_change_records(db=db)
    assert len(records) == 5
    assert {
        (uuid, key): record.properties[key]
        for uuid, record in records.items()
        for key in ("created_at", "updated_at")
        if key in record.properties
    } == {
        **{(uuid, "created_at"): "2026-03-01T09:30:00.000000Z" for uuid in records},
        (created.schema_change_id, "updated_at"): "2026-03-01T09:30:00.000000Z",
        (created.application_id, "updated_at"): "2026-03-01T09:30:00.000000Z",
        (created.step_id, "updated_at"): "2026-03-01T09:30:00.000000Z",
    }
    assert {
        record_id: records[record_id].properties["at"] for record_id in (created.application_id, created.step_id)
    } == {
        created.application_id: "2026-03-01T09:30:00.000000Z",
        created.step_id: "2026-03-01T09:30:00.000000Z",
    }


async def test_operation_values_keep_their_json_type_apart_from_a_value_not_set(
    db: InfrahubDatabase, empty_database: None
) -> None:
    def element_property(property_name: str, **values: object) -> SchemaOperation:
        return SchemaOperation.model_validate(
            {
                "operation_type": SchemaOperationType.ELEMENT_PROPERTY,
                "kind": "TestCar",
                "section": SchemaOperationSection.ATTRIBUTES,
                "element_name": "color",
                "property_name": property_name,
                **values,
            }
        )

    operations = [
        element_property("choices", value=["red", "blue"], previous_value=[]),
        element_property("parameters", value={"regex": "^[a-z]+$", "max_length": 10}, previous_value={}),
        element_property("optional", value=True, previous_value=False),
        element_property("label", value=None, previous_value="Color"),
        element_property("description", value="NULL", previous_value=None),
        element_property("order_weight"),
    ]
    repository = build_schema_change_repository(db=db)
    created = await repository.create_schema_change(
        branch=BRANCH_NAME,
        operations=operations,
        at=Timestamp(),
        user_id=SYSTEM_USER_ID,
        source=SchemaChangeSource.USER,
    )

    reader = build_schema_change_history_reader(db=db)
    pages = await reader.list_operations(schema_change_ids=[created.schema_change_id], limit=10, offset=0)

    assert [
        (
            stored.operation.property_name,
            stored.operation.has_value,
            stored.operation.value,
            stored.operation.has_previous_value,
            stored.operation.previous_value,
        )
        for stored in pages[created.schema_change_id].operations
    ] == [
        ("choices", True, ["red", "blue"], True, []),
        ("parameters", True, {"regex": "^[a-z]+$", "max_length": 10}, True, {}),
        ("optional", True, True, True, False),
        ("label", True, None, True, "Color"),
        ("description", True, "NULL", True, None),
        ("order_weight", False, None, False, None),
    ]


async def test_create_migration_records_stores_one_waiting_record_for_each_migration_in_order(
    db: InfrahubDatabase, empty_database: None
) -> None:
    history = await seed_schema_change_history(
        db=db, branches=[BranchHistorySeed(branch=BRANCH_NAME, changes=[SchemaChangeStatus.RUNNING])]
    )
    schema_change = history.schema_changes[0]
    migrations = [
        attribute_migration(migration_name="node.attribute.add", field_name="color"),
        attribute_migration(migration_name="attribute.kind.update", field_name="name"),
        attribute_migration(migration_name="node.attribute.add", field_name="color"),
    ]
    repository = build_schema_change_repository(db=db)
    step_id = await read_load_step_id(db=db, application_id=schema_change.application_id)

    await repository.create_migration_records(step_id=step_id, migrations=migrations)

    applications = await read_applications_with_migrations(db=db, schema_change_ids=[schema_change.id])
    assert [
        (
            migration.position,
            migration.migration_name,
            migration.schema_kind,
            migration.field_name,
            migration.status,
            migration.nbr_migrations_executed,
            list(migration.errors),
        )
        for migration in applications[schema_change.id][0].migrations
    ] == [
        (0, "node.attribute.add", "TestCar", "color", SchemaChangeMigrationStatus.WAITING, None, []),
        (1, "attribute.kind.update", "TestCar", "name", SchemaChangeMigrationStatus.WAITING, None, []),
        (2, "node.attribute.add", "TestCar", "color", SchemaChangeMigrationStatus.WAITING, None, []),
    ]


@dataclass(frozen=True)
class MigrationLinkCase:
    name: str
    causes: list[list[SchemaItemCause]]
    """The causes of each migration, in the order of the migrations."""

    expected_links: dict[int, list[tuple[int, str]]]
    """The links of each operation by its position, as the position of the migration record and the cause."""


MIGRATION_LINK_CASES: list[MigrationLinkCase] = [
    MigrationLinkCase(
        name="each_cause_is_one_edge_with_its_cause",
        causes=[[stated_cause(position=0)], [derived_cause(position=1)], [stated_cause(position=2)]],
        expected_links={0: [(0, "stated")], 1: [(1, "derived")], 2: [(2, "stated")]},
    ),
    MigrationLinkCase(
        name="a_migration_with_two_causes_gets_two_edges",
        causes=[[stated_cause(position=0), derived_cause(position=2)]],
        expected_links={0: [(0, "stated")], 1: [], 2: [(0, "derived")]},
    ),
    MigrationLinkCase(
        name="a_cause_whose_operation_is_not_stored_leaves_the_record_without_that_link",
        causes=[[stated_cause(position=1), derived_cause(position=3)], [derived_cause(position=7)]],
        expected_links={0: [], 1: [(0, "stated")], 2: []},
    ),
    MigrationLinkCase(
        name="a_migration_without_cause_gets_its_record_and_no_edge",
        causes=[[], [stated_cause(position=2)], []],
        expected_links={0: [], 1: [], 2: [(1, "stated")]},
    ),
]


def _position(record: StoredRecord) -> int:
    position = record.properties["position"]
    if not isinstance(position, int):
        raise TypeError(f"The position of a record is {position!r}")
    return position


@pytest.fixture(scope="class")
async def earlier_schema_change(db: InfrahubDatabase, empty_database_scope_class: None) -> None:
    """Store one schema change before the schema change of each case."""
    await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(
                branch=BRANCH_NAME,
                changes=[SchemaChangeStatus.APPLIED],
                nbr_operations=NBR_OPERATIONS_OF_EARLIER_SCHEMA_CHANGE,
            )
        ],
    )


class TestCreateMigrationRecordsLinks:
    """Each case stores a schema change of its own after the same earlier schema change."""

    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in MIGRATION_LINK_CASES])
    async def test_create_migration_records_links_each_record_to_the_stored_operations_that_caused_it(
        self, db: InfrahubDatabase, earlier_schema_change: None, test_case: MigrationLinkCase
    ) -> None:
        repository = build_schema_change_repository(db=db)
        created = await repository.create_schema_change(
            branch=BRANCH_NAME,
            operations=build_seeded_operations(nbr_operations=NBR_LINKED_OPERATIONS),
            at=Timestamp(),
            user_id=SYSTEM_USER_ID,
            source=SchemaChangeSource.USER,
        )
        nbr_links_before = await count_schema_operation_migration_links(db=db)

        await repository.create_migration_records(
            step_id=created.step_id,
            migrations=[
                attribute_migration(field_name=f"field{position}", causes=causes)
                for position, causes in enumerate(test_case.causes)
            ],
        )

        records = await read_schema_change_records(db=db)
        assert sorted(
            _position(records[migration_id])
            for migration_id in records[created.step_id].peers("SCHEMA_STEP_HAS_MIGRATION")
        ) == list(range(len(test_case.causes)))
        operation_ids = records[created.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value)
        assert len(operation_ids) == NBR_LINKED_OPERATIONS
        assert {
            _position(records[operation_id]): sorted(
                (_position(records[migration_id]), cause)
                for migration_id, cause in records[operation_id].causes(
                    SchemaChangeEdgeType.SCHEMA_OPERATION_CAUSED_MIGRATION.value
                )
            )
            for operation_id in operation_ids
        } == test_case.expected_links
        assert await count_schema_operation_migration_links(db=db) - nbr_links_before == sum(
            len(links) for links in test_case.expected_links.values()
        )


async def test_set_migration_records_status_changes_only_the_records_named(
    db: InfrahubDatabase, empty_database: None
) -> None:
    history = await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(
                branch=BRANCH_NAME,
                changes=[SchemaChangeStatus.RUNNING],
                migrations=[
                    MigrationSeed(migration=attribute_migration()),
                    MigrationSeed(migration=attribute_migration()),
                    MigrationSeed(migration=attribute_migration()),
                ],
            )
        ],
    )
    schema_change = history.schema_changes[0]
    repository = build_schema_change_repository(db=db)
    step_id = await read_load_step_id(db=db, application_id=schema_change.application_id)

    await repository.set_migration_records_status(
        step_id=step_id,
        positions=[0, 2],
        status=SchemaChangeMigrationStatus.FAILED,
        nbr_migrations_executed=3,
        errors=["first error", "second error"],
    )

    applications = await read_applications_with_migrations(db=db, schema_change_ids=[schema_change.id])
    assert [
        (migration.position, migration.status, migration.nbr_migrations_executed, list(migration.errors))
        for migration in applications[schema_change.id][0].migrations
    ] == [
        (0, SchemaChangeMigrationStatus.FAILED, 3, ["first error", "second error"]),
        (1, SchemaChangeMigrationStatus.WAITING, None, []),
        (2, SchemaChangeMigrationStatus.FAILED, 3, ["first error", "second error"]),
    ]


async def test_create_migration_records_of_a_missing_step_raises_and_creates_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)

    with pytest.raises(QueryError, match=r"Unable to execute the CYPHER query\."):
        await repository.create_migration_records(step_id=MISSING_STEP_ID, migrations=[attribute_migration()])

    assert await count_schema_change_records(db=db) == 0


async def test_mark_failed_sets_the_step_and_closes_each_migration_record_by_its_status(
    db: InfrahubDatabase, empty_database: None
) -> None:
    statuses_before = [
        SchemaChangeMigrationStatus.APPLIED,
        SchemaChangeMigrationStatus.FAILED,
        SchemaChangeMigrationStatus.RUNNING,
        SchemaChangeMigrationStatus.WAITING,
    ]
    history = await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(
                branch=BRANCH_NAME,
                changes=[SchemaChangeStatus.RUNNING],
                migrations=[
                    MigrationSeed(
                        migration=attribute_migration(field_name=f"field{position}"),
                        status=status,
                        errors=(MIGRATION_ERROR,) if status == SchemaChangeMigrationStatus.FAILED else (),
                    )
                    for position, status in enumerate(statuses_before)
                ],
            )
        ],
    )
    schema_change = history.schema_changes[0]
    step_id = await read_load_step_id(db=db, application_id=schema_change.application_id)

    marked = await build_schema_change_repository(db=db).mark_failed(
        schema_change_id=schema_change.id,
        step_id=step_id,
        error=FAILURE_ERROR,
        user_id=SYSTEM_USER_ID,
    )

    assert marked is True
    records = await read_schema_change_records(db=db)
    assert {record_id: records[record_id].properties["status"] for record_id in (schema_change.id, step_id)} == {
        schema_change.id: "failed",
        step_id: "failed",
    }

    applications = await read_applications_with_migrations(db=db, schema_change_ids=[schema_change.id])
    [application] = applications[schema_change.id]
    assert (application.application.status.value, application.application.error) == ("failed", FAILURE_ERROR)
    assert [(migration.position, migration.status, list(migration.errors)) for migration in application.migrations] == [
        (0, SchemaChangeMigrationStatus.ROLLED_BACK, []),
        (1, SchemaChangeMigrationStatus.FAILED, [MIGRATION_ERROR]),
        (2, SchemaChangeMigrationStatus.FAILED, [FAILURE_ERROR]),
        (3, SchemaChangeMigrationStatus.CANCELLED, []),
    ]


async def test_mark_applied_of_a_schema_change_deleted_with_its_branch_returns_false_and_stores_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)
    at = Timestamp()
    created = await repository.create_schema_change(
        branch=OTHER_BRANCH_NAME,
        operations=build_seeded_operations(nbr_operations=1),
        at=at,
        user_id=SYSTEM_USER_ID,
        source=SchemaChangeSource.USER,
    )
    assert await count_schema_change_records(db=db, uuids=[created.schema_change_id, created.application_id]) == 2
    await repository.delete_branch_schema_changes(branch=OTHER_BRANCH_NAME, batch_size=10)

    applied = await repository.mark_applied(
        schema_change_id=created.schema_change_id,
        step_id=created.step_id,
        version=1,
        parent_id=None,
        applied_at=at,
        user_id=SYSTEM_USER_ID,
    )

    assert applied is False
    assert await count_schema_change_records(db=db) == 0


async def test_mark_failed_of_a_schema_change_deleted_with_its_branch_returns_false_and_stores_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)
    created = await repository.create_schema_change(
        branch=OTHER_BRANCH_NAME,
        operations=build_seeded_operations(nbr_operations=1),
        at=Timestamp(),
        user_id=SYSTEM_USER_ID,
        source=SchemaChangeSource.USER,
    )
    await repository.delete_branch_schema_changes(branch=OTHER_BRANCH_NAME, batch_size=10)

    marked = await repository.mark_failed(
        schema_change_id=created.schema_change_id,
        step_id=created.step_id,
        error=FAILURE_ERROR,
        user_id=SYSTEM_USER_ID,
    )

    assert marked is False
    assert await count_schema_change_records(db=db) == 0


async def test_mark_failed_if_running_sets_the_step_of_a_running_schema_change_only_and_leaves_its_migration_records(
    db: InfrahubDatabase, empty_database: None
) -> None:
    statuses_before = [
        SchemaChangeMigrationStatus.APPLIED,
        SchemaChangeMigrationStatus.FAILED,
        SchemaChangeMigrationStatus.RUNNING,
        SchemaChangeMigrationStatus.WAITING,
    ]
    history = await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(
                branch=BRANCH_NAME,
                changes=[SchemaChangeStatus.APPLIED, SchemaChangeStatus.RUNNING],
                migrations=[
                    MigrationSeed(
                        migration=attribute_migration(field_name=f"field{position}"),
                        status=status,
                        errors=(MIGRATION_ERROR,) if status == SchemaChangeMigrationStatus.FAILED else (),
                    )
                    for position, status in enumerate(statuses_before)
                ],
            )
        ],
    )
    applied_change, running_change = history.schema_changes
    records_before = await read_branch_schema_change_records(db=db, branch=BRANCH_NAME)
    repository = build_schema_change_repository(db=db)
    applied_step_id = await read_load_step_id(db=db, application_id=applied_change.application_id)
    running_step_id = await read_load_step_id(db=db, application_id=running_change.application_id)

    applied_result = await repository.mark_failed_if_running(
        schema_change_id=applied_change.id,
        step_id=applied_step_id,
        error=FAILURE_ERROR,
        user_id=SYSTEM_USER_ID,
    )
    running_result = await repository.mark_failed_if_running(
        schema_change_id=running_change.id,
        step_id=running_step_id,
        error=FAILURE_ERROR,
        user_id=SYSTEM_USER_ID,
    )

    assert (applied_result, running_result) == (False, True)
    stored_records = await read_schema_change_records(db=db)
    assert {
        step_id: stored_records[step_id].properties["status"] for step_id in (applied_step_id, running_step_id)
    } == {applied_step_id: "applied", running_step_id: "failed"}
    records_after = await read_branch_schema_change_records(db=db, branch=BRANCH_NAME)
    assert records_after[applied_change.id] == records_before[applied_change.id]
    assert records_after[applied_change.application_id] == records_before[applied_change.application_id]
    assert records_after[running_change.id].properties["status"] == SchemaChangeStatus.FAILED.value
    applications = await read_applications_with_migrations(
        db=db, schema_change_ids=[applied_change.id, running_change.id]
    )
    assert [
        (
            application.application.status.value,
            [(migration.position, migration.status, list(migration.errors)) for migration in application.migrations],
        )
        for schema_change_id in (applied_change.id, running_change.id)
        for application in applications[schema_change_id]
    ] == [
        (
            "applied",
            [
                (0, SchemaChangeMigrationStatus.APPLIED, []),
                (1, SchemaChangeMigrationStatus.FAILED, [MIGRATION_ERROR]),
                (2, SchemaChangeMigrationStatus.RUNNING, []),
                (3, SchemaChangeMigrationStatus.WAITING, []),
            ],
        ),
        (
            "failed",
            [
                (0, SchemaChangeMigrationStatus.APPLIED, []),
                (1, SchemaChangeMigrationStatus.FAILED, [MIGRATION_ERROR]),
                (2, SchemaChangeMigrationStatus.RUNNING, []),
                (3, SchemaChangeMigrationStatus.WAITING, []),
            ],
        ),
    ]


async def test_highest_applied_version_ignores_the_schema_changes_that_are_not_applied_and_other_branches(
    db: InfrahubDatabase, empty_database: None
) -> None:
    history = await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(
                branch=BRANCH_NAME,
                changes=[
                    SchemaChangeStatus.APPLIED,
                    SchemaChangeStatus.APPLIED,
                    SchemaChangeStatus.FAILED,
                    SchemaChangeStatus.RUNNING,
                ],
            ),
            BranchHistorySeed(
                branch=OTHER_BRANCH_NAME,
                changes=[SchemaChangeStatus.APPLIED, SchemaChangeStatus.APPLIED, SchemaChangeStatus.APPLIED],
            ),
        ],
    )
    repository = build_schema_change_repository(db=db)

    assert await repository.get_highest_applied_version(branch=BRANCH_NAME) == AppliedSchemaChangeVersion(
        schema_change_id=history.applied_on_branch(BRANCH_NAME)[1].id, version=2
    )
    assert await repository.get_highest_applied_version(branch="branch-without-schema-change") is None


async def test_highest_applied_version_at_counts_the_schema_changes_applied_at_or_before_the_time(
    db: InfrahubDatabase, empty_database: None
) -> None:
    before_first = Timestamp()
    history = await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(branch=BRANCH_NAME, changes=[SchemaChangeStatus.APPLIED, SchemaChangeStatus.APPLIED])
        ],
    )
    first, second = history.applied_on_branch(BRANCH_NAME)
    repository = build_schema_change_repository(db=db)

    assert [
        await repository.get_highest_applied_version_at(branch=BRANCH_NAME, at=at)
        for at in (before_first, first.at, second.at)
    ] == [
        None,
        AppliedSchemaChangeVersion(schema_change_id=first.id, version=1),
        AppliedSchemaChangeVersion(schema_change_id=second.id, version=2),
    ]
