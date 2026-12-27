from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Protocol

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.models import SchemaBranchHash
from infrahub.core.schema_change.enums import (
    SchemaChangeEdgeType,
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
    SchemaChangeMigrationStatus,
    SchemaChangeSource,
    SchemaChangeStatus,
    SchemaChangeStepDirection,
    SchemaOperationNodeType,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import (
    build_schema_change_history_reader,
    build_schema_change_impact_repository,
    build_schema_change_repository,
)
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.replay.planner import StoredSchemaChange
from infrahub.core.schema_change.repository import (
    AppliedSchemaChangeRange,
    AppliedSchemaChanges,
    AppliedSchemaChangeVersion,
    RebasedSchemaChange,
    RunningStagedApply,
    SchemaChangeRepository,
    StagedSchemaChange,
    StagedSchemaVersion,
    StartedApply,
)
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import BranchNotFoundError, QueryError
from tests.component.core.schema_change.helpers import (
    BUILT_IMPACT_NBR_OPERATIONS,
    NBR_RECORDS_OF_A_COMPLETED_STAGED_CHANGE,
    NBR_RECORDS_OF_A_FAILED_APPLY,
    NBR_RECORDS_OF_A_REFUSED_APPLY,
    NO_RESOLUTION_HASH,
    STAGING_USER_ID,
    WAITING_WRITE_DEADLINE_SECONDS,
    apply_record_ids,
    build_direct_planned_step,
    complete_staged_impact,
    read_load_step_id,
    set_schema_change_status,
    stage_with_completed_impact,
    staged_record_ids,
    start_apply_of_staged_schema_change,
    store_applied_rebase,
    store_applied_schema_change,
    store_failed_apply,
    store_refused_apply,
)
from tests.helpers.blocked_transactions import wait_for_a_blocked_transaction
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
    read_schema_change_records,
    seed_schema_change_history,
    seeded_operation_value,
    stated_cause,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping

    from infrahub.core.models import SchemaItemCause
    from infrahub.database import InfrahubDatabase
    from tests.helpers.schema_change import SeededSchemaChange, StoredSchemaChangeRecord

BRANCH_NAME = "main"
OTHER_BRANCH_NAME = "other-branch"
MISSING_RECORD_ID = "5c8e1f2d-7a3b-4e96-8d10-b2f4a6c9e357"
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
            "target_branch": BRANCH_NAME,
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
            "kind_counts": "[]",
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


def _position(record: StoredSchemaChangeRecord) -> int:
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
        await repository.create_migration_records(step_id=MISSING_RECORD_ID, migrations=[attribute_migration()])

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


NBR_LISTED_OPERATIONS = 2
BRANCH_WITHOUT_SCHEMA_CHANGE = "branch-without-schema-change"


@dataclass(frozen=True)
class AppliedHistory:
    main: list[SeededSchemaChange]
    """The applied schema changes of main, with the versions 1, 2 and 3."""

    other: list[SeededSchemaChange]
    """The applied schema changes of the other branch, with the versions 3 and 4."""

    before_first: Timestamp


@pytest.fixture(scope="class")
async def applied_history(db: InfrahubDatabase, empty_database_scope_class: None) -> AppliedHistory:
    """Store applied, failed and running schema changes on two branches, and a staged one with the highest version of each."""
    before_first = Timestamp()
    history = await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(
                branch=BRANCH_NAME,
                changes=[
                    SchemaChangeStatus.APPLIED,
                    SchemaChangeStatus.APPLIED,
                    SchemaChangeStatus.FAILED,
                    SchemaChangeStatus.APPLIED,
                    SchemaChangeStatus.APPLIED,
                ],
                nbr_operations=NBR_LISTED_OPERATIONS,
            ),
            BranchHistorySeed(
                branch=OTHER_BRANCH_NAME,
                changes=[
                    SchemaChangeStatus.APPLIED,
                    SchemaChangeStatus.RUNNING,
                    SchemaChangeStatus.APPLIED,
                    SchemaChangeStatus.APPLIED,
                ],
                nbr_operations=NBR_LISTED_OPERATIONS,
                first_version=3,
            ),
        ],
    )
    *main, staged_on_main = history.applied_on_branch(BRANCH_NAME)
    *other, staged_on_other = history.applied_on_branch(OTHER_BRANCH_NAME)
    for staged in (staged_on_main, staged_on_other):
        await set_schema_change_status(db=db, schema_change_id=staged.id, status=SchemaChangeStatus.STAGED.value)
    return AppliedHistory(main=main, other=other, before_first=before_first)


@dataclass(frozen=True)
class AppliedRangeCase:
    name: str
    branch: str
    after: int | None
    """The index of the applied schema change of main whose time is the lower bound; none for no lower bound."""

    at_or_before: int | None
    """The index of the applied schema change of main whose time is the upper bound; none for no upper bound."""

    expected_versions: list[int]
    expected_highest_version: int | None
    expected_highest_version_at_or_before: int | None


APPLIED_RANGE_CASES: list[AppliedRangeCase] = [
    AppliedRangeCase(
        name="no_bound_returns_every_applied_schema_change",
        branch=BRANCH_NAME,
        after=None,
        at_or_before=None,
        expected_versions=[1, 2, 3],
        expected_highest_version=3,
        expected_highest_version_at_or_before=3,
    ),
    AppliedRangeCase(
        name="lower_bound_leaves_out_the_schema_change_applied_at_that_time",
        branch=BRANCH_NAME,
        after=0,
        at_or_before=None,
        expected_versions=[2, 3],
        expected_highest_version=3,
        expected_highest_version_at_or_before=3,
    ),
    AppliedRangeCase(
        name="upper_bound_keeps_the_schema_change_applied_at_that_time",
        branch=BRANCH_NAME,
        after=0,
        at_or_before=1,
        expected_versions=[2],
        expected_highest_version=3,
        expected_highest_version_at_or_before=2,
    ),
    AppliedRangeCase(
        name="range_without_a_schema_change_returns_the_highest_version_from_before_its_lower_bound",
        branch=BRANCH_NAME,
        after=1,
        at_or_before=1,
        expected_versions=[],
        expected_highest_version=3,
        expected_highest_version_at_or_before=2,
    ),
    AppliedRangeCase(
        name="upper_bound_before_every_schema_change_of_the_branch_returns_no_highest_version_at_it",
        branch=OTHER_BRANCH_NAME,
        after=None,
        at_or_before=0,
        expected_versions=[],
        expected_highest_version=4,
        expected_highest_version_at_or_before=None,
    ),
    AppliedRangeCase(
        name="empty_range_still_returns_the_highest_version",
        branch=BRANCH_NAME,
        after=2,
        at_or_before=None,
        expected_versions=[],
        expected_highest_version=3,
        expected_highest_version_at_or_before=3,
    ),
    AppliedRangeCase(
        name="other_branch_returns_its_own_schema_changes",
        branch=OTHER_BRANCH_NAME,
        after=None,
        at_or_before=None,
        expected_versions=[3, 4],
        expected_highest_version=4,
        expected_highest_version_at_or_before=4,
    ),
    AppliedRangeCase(
        name="branch_without_schema_change_returns_none",
        branch=BRANCH_WITHOUT_SCHEMA_CHANGE,
        after=None,
        at_or_before=None,
        expected_versions=[],
        expected_highest_version=None,
        expected_highest_version_at_or_before=None,
    ),
]


class TestListAppliedSchemaChanges:
    """Every test reads the same schema changes of two branches."""

    async def test_highest_versions_include_only_applied_changes_on_each_requested_branch(
        self, db: InfrahubDatabase, applied_history: AppliedHistory
    ) -> None:
        versions = await build_schema_change_repository(db=db).get_highest_applied_versions(
            branches=(BRANCH_NAME, OTHER_BRANCH_NAME, BRANCH_WITHOUT_SCHEMA_CHANGE)
        )

        assert versions == {BRANCH_NAME: 3, OTHER_BRANCH_NAME: 4, BRANCH_WITHOUT_SCHEMA_CHANGE: None}

    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in APPLIED_RANGE_CASES])
    async def test_list_applied_schema_changes_returns_the_applied_ones_of_the_range_and_both_highest_versions(
        self, db: InfrahubDatabase, applied_history: AppliedHistory, test_case: AppliedRangeCase
    ) -> None:
        repository = build_schema_change_repository(db=db)

        applied = await repository.list_applied_schema_changes(
            ranges=[
                AppliedSchemaChangeRange(
                    branch=test_case.branch,
                    applied_after=applied_history.main[test_case.after].at if test_case.after is not None else None,
                    applied_at_or_before=applied_history.main[test_case.at_or_before].at
                    if test_case.at_or_before is not None
                    else None,
                )
            ]
        )

        assert list(applied) == [test_case.branch]
        assert [
            schema_change.version for schema_change in applied[test_case.branch].schema_changes
        ] == test_case.expected_versions
        assert applied[test_case.branch].highest_version == test_case.expected_highest_version
        assert applied[test_case.branch].highest_version_at_or_before == test_case.expected_highest_version_at_or_before

    async def test_list_applied_schema_changes_reads_several_ranges_with_the_operations_in_stored_order(
        self, db: InfrahubDatabase, applied_history: AppliedHistory
    ) -> None:
        repository = build_schema_change_repository(db=db)
        operations = tuple(build_seeded_operations(nbr_operations=NBR_LISTED_OPERATIONS))

        applied = await repository.list_applied_schema_changes(
            ranges=[
                AppliedSchemaChangeRange(branch=OTHER_BRANCH_NAME),
                AppliedSchemaChangeRange(
                    branch=BRANCH_NAME,
                    applied_after=applied_history.before_first,
                    applied_at_or_before=applied_history.main[1].at,
                ),
            ]
        )

        assert applied == {
            OTHER_BRANCH_NAME: AppliedSchemaChanges(
                schema_changes=tuple(
                    StoredSchemaChange(
                        schema_change_id=seeded.id,
                        version=version,
                        applied_at=seeded.at,
                        summary="testcar_color_update_and_1_more",
                        source=SchemaChangeSource.USER,
                        operations=operations,
                    )
                    for version, seeded in zip((3, 4), applied_history.other, strict=True)
                ),
                highest_version=4,
                highest_version_at_or_before=4,
            ),
            BRANCH_NAME: AppliedSchemaChanges(
                schema_changes=tuple(
                    StoredSchemaChange(
                        schema_change_id=seeded.id,
                        version=version,
                        applied_at=seeded.at,
                        summary="testcar_color_update_and_1_more",
                        source=SchemaChangeSource.USER,
                        operations=operations,
                    )
                    for version, seeded in zip((1, 2), applied_history.main[:2], strict=True)
                ),
                highest_version=3,
                highest_version_at_or_before=2,
            ),
        }

    async def test_list_applied_schema_changes_refuses_two_ranges_of_one_branch(
        self, db: InfrahubDatabase, applied_history: AppliedHistory
    ) -> None:
        repository = build_schema_change_repository(db=db)

        with pytest.raises(ValueError, match=r"more than one range for the branch main"):
            await repository.list_applied_schema_changes(
                ranges=[
                    AppliedSchemaChangeRange(branch=BRANCH_NAME),
                    AppliedSchemaChangeRange(branch=BRANCH_NAME, applied_after=applied_history.before_first),
                ]
            )


def _operations_before_a_rename() -> list[SchemaOperation]:
    return [
        SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_PROPERTY,
            kind="TestCar",
            section=SchemaOperationSection.ATTRIBUTES,
            element_name="color",
            property_name="label",
            value="Colour",
            previous_value="Color",
        ),
        SchemaOperation(
            operation_type=SchemaOperationType.NODE_PROPERTY,
            kind="TestCar",
            property_name="display_labels",
            value=["name__value", "color__value"],
            previous_value=["color__value"],
        ),
        SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_REMOVE,
            kind="TestCar",
            section=SchemaOperationSection.RELATIONSHIPS,
            element_name="owner",
        ),
    ]


def _operations_after_a_rename() -> list[SchemaOperation]:
    return [
        SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_PROPERTY,
            kind="TestVehicle",
            section=SchemaOperationSection.ATTRIBUTES,
            element_name="paint",
            property_name="label",
            value="Colour",
            previous_value="Color",
        ),
        SchemaOperation(
            operation_type=SchemaOperationType.NODE_PROPERTY,
            kind="TestVehicle",
            property_name="display_labels",
            value=["name__value", "paint__value"],
            previous_value=["paint__value"],
        ),
        SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_REMOVE,
            kind="TestVehicle",
            section=SchemaOperationSection.RELATIONSHIPS,
            element_name="owner",
        ),
    ]


async def test_rewrite_applied_schema_changes_changes_and_removes_only_the_applied_schema_changes_of_the_branch(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)
    stored_operations = _operations_before_a_rename()
    on_main = await store_applied_schema_change(
        repository=repository, branch=BRANCH_NAME, operations=stored_operations, version=4
    )
    first, removed, last, staged = [
        await store_applied_schema_change(
            repository=repository, branch=OTHER_BRANCH_NAME, operations=stored_operations, version=version
        )
        for version in (1, 2, 3, 4)
    ]
    await set_schema_change_status(
        db=db, schema_change_id=staged.schema_change_id, status=SchemaChangeStatus.STAGED.value
    )
    for created in (first, removed):
        await repository.create_migration_records(
            step_id=created.step_id,
            migrations=[
                attribute_migration(causes=[stated_cause(position=1)]),
                attribute_migration(causes=[stated_cause(position=2)]),
            ],
        )
    rebase = await store_applied_rebase(
        db=db,
        default_branch=BRANCH_NAME,
        branch=OTHER_BRANCH_NAME,
        branched_from=Timestamp(),
        at=Timestamp(),
        steps=[
            replace(
                build_direct_planned_step(schema_change_id=created.schema_change_id, operations=stored_operations),
                direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
            )
            for created in (first, removed)
        ],
    )
    before = await read_schema_change_records(db=db)
    label, _, removal = _operations_after_a_rename()

    await repository.rewrite_applied_schema_changes(
        branch=OTHER_BRANCH_NAME,
        schema_changes=[
            RebasedSchemaChange(
                schema_change_id=first.schema_change_id, operations=(label, removal), operation_positions=(0, 2)
            ),
            RebasedSchemaChange(schema_change_id=removed.schema_change_id, operations=(), operation_positions=()),
            *(
                RebasedSchemaChange(
                    schema_change_id=created.schema_change_id, operations=(label,), operation_positions=(0,)
                )
                for created in (last, staged, on_main)
            ),
        ],
        version=5,
        parent_id=on_main.schema_change_id,
    )

    after = await read_schema_change_records(db=db)
    first_operations, removed_operations, last_operations = (
        sorted(
            before[created.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value),
            key=lambda operation_id: _position(before[operation_id]),
        )
        for created in (first, removed, last)
    )
    assert before.keys() - after.keys() == {
        first_operations[1],
        *last_operations[1:],
        removed.schema_change_id,
        removed.application_id,
        removed.step_id,
        *removed_operations,
        *before[removed.step_id].peers(SchemaChangeEdgeType.SCHEMA_STEP_HAS_MIGRATION.value),
    }
    assert after.keys() <= before.keys()
    assert _changed_records(before=before, after=after) == {
        first.schema_change_id: {"summary": "testvehicle_paint_update_and_1_more", "version": 5},
        first_operations[0]: {"kind": "TestVehicle", "element_name": "paint"},
        first_operations[2]: {"kind": "TestVehicle", "position": 1},
        last.schema_change_id: {"summary": "testvehicle_paint_update", "version": 6},
        last_operations[0]: {"kind": "TestVehicle", "element_name": "paint"},
    }
    parent_edge = SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_PARENT.value
    assert after[first.schema_change_id].peers(parent_edge) == [on_main.schema_change_id]
    assert after[last.schema_change_id].peers(parent_edge) == [first.schema_change_id]
    caused_migration = SchemaChangeEdgeType.SCHEMA_OPERATION_CAUSED_MIGRATION.value
    assert after[first_operations[2]].peers(caused_migration) == before[first_operations[2]].peers(caused_migration)
    step_edge = SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_STEP.value
    assert set(after[first.schema_change_id].peers(step_edge)) == {first.step_id, rebase.step_ids[0]}
    applied = await repository.list_applied_schema_changes(ranges=[AppliedSchemaChangeRange(branch=OTHER_BRANCH_NAME)])
    assert [
        (schema_change.schema_change_id, schema_change.version, schema_change.operations)
        for schema_change in applied[OTHER_BRANCH_NAME].schema_changes
    ] == [
        (first.schema_change_id, 5, (label, removal)),
        (last.schema_change_id, 6, (label,)),
    ]


UPGRADE_VERSION = 7
UPGRADE_RENAME = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind="TestCar",
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="color",
    property_name="name",
    value="paint",
    previous_value="color",
)
UPGRADE_KIND_CHANGE = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind="TestCar",
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="paint",
    property_name="kind",
    value="TextArea",
    previous_value="Text",
)
UPGRADE_REMOVAL = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_REMOVE,
    kind="TestCar",
    section=SchemaOperationSection.RELATIONSHIPS,
    element_name="owner",
)
NBR_RECORDS_OF_THREE_LOADS = 15
"""Three loads, each with a schema change, one operation, one application, one step and one migration record."""


async def _seed_branches_for_a_replacement(db: InfrahubDatabase) -> str:
    """Store one schema change on main, loads with migration records on the other branch, and return the one of main."""
    migrations = [MigrationSeed(migration=attribute_migration(), status=SchemaChangeMigrationStatus.APPLIED)]
    history = await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(branch=BRANCH_NAME, changes=[SchemaChangeStatus.APPLIED], migrations=migrations),
            BranchHistorySeed(
                branch=OTHER_BRANCH_NAME,
                changes=[SchemaChangeStatus.APPLIED, SchemaChangeStatus.FAILED, SchemaChangeStatus.RUNNING],
                migrations=migrations,
                first_version=2,
            ),
        ],
    )
    return history.on_branch(BRANCH_NAME)[0].id


async def test_replace_with_upgrade_schema_change_deletes_the_records_of_the_branch_and_stores_one_schema_change_for_each_group(
    db: InfrahubDatabase, empty_database: None
) -> None:
    parent_id = await _seed_branches_for_a_replacement(db=db)
    kept = await read_branch_schema_change_records(db=db, branch=BRANCH_NAME)
    replaced = await read_branch_schema_change_records(db=db, branch=OTHER_BRANCH_NAME)
    assert len(replaced) == NBR_RECORDS_OF_THREE_LOADS
    repository = build_schema_change_repository(db=db)
    at = Timestamp()

    created_ids = await repository.replace_with_upgrade_schema_change(
        branch=OTHER_BRANCH_NAME,
        operation_groups=[[UPGRADE_RENAME], [UPGRADE_KIND_CHANGE, UPGRADE_REMOVAL]],
        version=UPGRADE_VERSION,
        parent_id=parent_id,
        at=at,
    )

    assert len(created_ids) == 2
    renames_id, others_id = created_ids
    records = await read_schema_change_records(db=db)
    assert await read_branch_schema_change_records(db=db, branch=BRANCH_NAME) == kept
    assert replaced.keys().isdisjoint(records.keys())
    nbr_created_records = 5
    assert len(records) == len(kept) + nbr_created_records
    expected_properties = {
        "branch": OTHER_BRANCH_NAME,
        "status": "applied",
        "source": "upgrade",
        "format_version": 1,
        "applied_at": at.to_string(),
        "created_at": at.to_string(),
        "created_by": SYSTEM_USER_ID,
        "updated_at": at.to_string(),
        "updated_by": SYSTEM_USER_ID,
    }
    assert records[renames_id].properties == {
        **expected_properties,
        "uuid": renames_id,
        "version": UPGRADE_VERSION,
        "summary": "testcar_color_update",
    }
    assert records[others_id].properties == {
        **expected_properties,
        "uuid": others_id,
        "version": UPGRADE_VERSION + 1,
        "summary": "testcar_paint_update_and_1_more",
    }
    assert records[renames_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_PARENT.value) == [parent_id]
    assert records[others_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_PARENT.value) == [renames_id]
    assert {edge_type for schema_change_id in created_ids for edge_type, _, _ in records[schema_change_id].edges} == {
        SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_PARENT.value,
        SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value,
    }
    applied = await repository.list_applied_schema_changes(ranges=[AppliedSchemaChangeRange(branch=OTHER_BRANCH_NAME)])
    assert applied[OTHER_BRANCH_NAME] == AppliedSchemaChanges(
        schema_changes=(
            StoredSchemaChange(
                schema_change_id=renames_id,
                version=UPGRADE_VERSION,
                applied_at=at,
                summary="testcar_color_update",
                source=SchemaChangeSource.UPGRADE,
                operations=(UPGRADE_RENAME,),
            ),
            StoredSchemaChange(
                schema_change_id=others_id,
                version=UPGRADE_VERSION + 1,
                applied_at=at,
                summary="testcar_paint_update_and_1_more",
                source=SchemaChangeSource.UPGRADE,
                operations=(UPGRADE_KIND_CHANGE, UPGRADE_REMOVAL),
            ),
        ),
        highest_version=UPGRADE_VERSION + 1,
        highest_version_at_or_before=UPGRADE_VERSION + 1,
    )


@pytest.mark.parametrize(
    ("operation_groups", "expected_summaries"),
    [
        pytest.param([], [], id="no_group_stores_no_schema_change"),
        pytest.param([[], []], [], id="empty_groups_store_no_schema_change"),
        pytest.param([[], [UPGRADE_REMOVAL]], ["testcar_owner_remove"], id="one_group_takes_the_version_given"),
    ],
)
async def test_replace_with_upgrade_schema_change_stores_nothing_for_an_empty_group(
    db: InfrahubDatabase,
    empty_database: None,
    operation_groups: list[list[SchemaOperation]],
    expected_summaries: list[str],
) -> None:
    await _seed_branches_for_a_replacement(db=db)
    repository = build_schema_change_repository(db=db)

    created_ids = await repository.replace_with_upgrade_schema_change(
        branch=OTHER_BRANCH_NAME,
        operation_groups=operation_groups,
        version=UPGRADE_VERSION,
        parent_id=None,
        at=Timestamp(),
    )

    stored = await read_branch_schema_change_records(db=db, branch=OTHER_BRANCH_NAME)
    assert len(created_ids) == len(expected_summaries)
    assert [
        (stored[schema_change_id].properties["summary"], stored[schema_change_id].properties["version"])
        for schema_change_id in created_ids
    ] == [(summary, UPGRADE_VERSION) for summary in expected_summaries]
    nbr_records_of_one_schema_change_with_one_operation = 2
    assert len(stored) == len(created_ids) * nbr_records_of_one_schema_change_with_one_operation


async def test_replace_with_upgrade_schema_change_writes_nothing_when_the_transaction_of_the_caller_rolls_back(
    db: InfrahubDatabase, empty_database: None
) -> None:
    parent_id = await _seed_branches_for_a_replacement(db=db)
    before = await read_schema_change_records(db=db)

    with pytest.raises(RuntimeError, match=r"The caller stops its transaction"):
        async with db.start_transaction() as dbt:
            created_ids = await build_schema_change_repository(db=dbt).replace_with_upgrade_schema_change(
                branch=OTHER_BRANCH_NAME,
                operation_groups=[[UPGRADE_RENAME], [UPGRADE_KIND_CHANGE]],
                version=UPGRADE_VERSION,
                parent_id=parent_id,
                at=Timestamp(),
            )
            assert len(created_ids) == 2
            raise RuntimeError("The caller stops its transaction")

    assert await read_schema_change_records(db=db) == before


NBR_STAGED_OPERATIONS = 3


def _staged_operations(first_position: int) -> list[SchemaOperation]:
    """Return operations told apart from those of another staging by their values."""
    return build_seeded_operations(nbr_operations=first_position + NBR_STAGED_OPERATIONS)[first_position:]


async def test_stage_schema_change_stores_a_staged_change_with_its_operations_and_a_running_impact(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)
    operations = _staged_operations(first_position=0)
    at = Timestamp()

    staged = await repository.stage_schema_change(
        branch=OTHER_BRANCH_NAME, operations=operations, at=at, user_id=STAGING_USER_ID
    )
    assert staged is not None

    records = await read_schema_change_records(db=db)
    schema_change = records[staged.schema_change_id]
    operation_ids = schema_change.peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value)
    assert schema_change.properties == {
        "uuid": staged.schema_change_id,
        "branch": OTHER_BRANCH_NAME,
        "status": SchemaChangeStatus.STAGED.value,
        "source": SchemaChangeSource.USER.value,
        "summary": "testcar_color_update_and_2_more",
        "format_version": 1,
        "created_at": at.to_string(),
        "created_by": STAGING_USER_ID,
        "updated_at": at.to_string(),
        "updated_by": STAGING_USER_ID,
    }
    assert len(schema_change.edges) == len(operation_ids) == NBR_STAGED_OPERATIONS
    assert sorted(
        (_position(records[operation_id]), records[operation_id].properties["value"]) for operation_id in operation_ids
    ) == [(position, f'"{seeded_operation_value(position)}"') for position in range(NBR_STAGED_OPERATIONS)]
    impact = records[staged.impact_id]
    assert impact.label == "SchemaChangeImpact"
    assert impact.properties == {
        "uuid": staged.impact_id,
        "impact_type": SchemaChangeImpactType.STAGED.value,
        "branch": OTHER_BRANCH_NAME,
        "status": SchemaChangeImpactStatus.WAITING.value,
        "calculated_at": at.to_string(),
        "calculated_by": STAGING_USER_ID,
        "resolutions_hash": NO_RESOLUTION_HASH,
        "refusals": [],
        "invalid_operations": "[]",
    }
    assert impact.edges == ((SchemaChangeEdgeType.SCHEMA_IMPACT_HAS_SCHEMA_CHANGE.value, staged.schema_change_id, ""),)
    nbr_records_of_the_change_and_its_impact = 2
    assert len(records) == NBR_STAGED_OPERATIONS + nbr_records_of_the_change_and_its_impact


@dataclass(frozen=True)
class StagedTwice:
    first: StagedSchemaChange
    first_record_ids: list[str]
    """The first staged change of the branch, its operations and its impact."""

    second: StagedSchemaChange
    second_operations: list[SchemaOperation]
    second_at: Timestamp
    kept_before: dict[str, StoredSchemaChangeRecord]
    """The records of the applied schema change of the branch and of the staged change of another branch, before the second staging."""


@pytest.fixture(scope="class")
async def staged_twice(db: InfrahubDatabase, empty_database_scope_class: None) -> StagedTwice:
    """Stage two schema changes in turn on a branch that holds an applied one, next to a staged change of another branch."""
    repository = build_schema_change_repository(db=db)
    await store_applied_schema_change(
        repository=repository, branch=BRANCH_NAME, operations=build_seeded_operations(nbr_operations=2), version=1
    )
    await repository.stage_schema_change(
        branch=OTHER_BRANCH_NAME,
        operations=_staged_operations(first_position=10),
        at=Timestamp(),
        user_id=SYSTEM_USER_ID,
    )
    kept_before = await read_schema_change_records(db=db)
    first = await repository.stage_schema_change(
        branch=BRANCH_NAME, operations=_staged_operations(first_position=20), at=Timestamp(), user_id=SYSTEM_USER_ID
    )
    assert first is not None
    records = await read_schema_change_records(db=db)
    first_record_ids = [
        first.schema_change_id,
        first.impact_id,
        *records[first.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value),
    ]
    second_operations = _staged_operations(first_position=30)
    second_at = Timestamp()
    second = await repository.stage_schema_change(
        branch=BRANCH_NAME, operations=second_operations, at=second_at, user_id=STAGING_USER_ID
    )
    assert second is not None
    return StagedTwice(
        first=first,
        first_record_ids=first_record_ids,
        second=second,
        second_operations=second_operations,
        second_at=second_at,
        kept_before=kept_before,
    )


class TestStageSchemaChangeAgain:
    async def test_staging_again_gives_a_new_schema_change_and_a_new_impact(
        self, db: InfrahubDatabase, staged_twice: StagedTwice
    ) -> None:
        records = await read_schema_change_records(db=db)

        assert staged_twice.second.schema_change_id != staged_twice.first.schema_change_id
        assert staged_twice.second.impact_id != staged_twice.first.impact_id
        assert records[staged_twice.second.impact_id].peers(
            SchemaChangeEdgeType.SCHEMA_IMPACT_HAS_SCHEMA_CHANGE.value
        ) == [staged_twice.second.schema_change_id]

    async def test_staging_again_deletes_the_first_staged_change_with_its_operations_and_its_impact(
        self, db: InfrahubDatabase, staged_twice: StagedTwice
    ) -> None:
        nbr_first_records = NBR_STAGED_OPERATIONS + 2

        assert len(staged_twice.first_record_ids) == nbr_first_records
        assert await count_schema_change_records(db=db, uuids=staged_twice.first_record_ids) == 0

    async def test_staging_again_keeps_the_applied_schema_changes_of_the_branch_and_the_staged_change_of_another_branch(
        self, db: InfrahubDatabase, staged_twice: StagedTwice
    ) -> None:
        records = await read_schema_change_records(db=db)

        assert {
            record_id: record for record_id, record in records.items() if record_id in staged_twice.kept_before
        } == staged_twice.kept_before
        assert sorted(
            (record.properties["branch"], record.properties["status"])
            for record in records.values()
            if record.label == "SchemaChange"
        ) == [(BRANCH_NAME, "applied"), (BRANCH_NAME, "staged"), (OTHER_BRANCH_NAME, "staged")]

    async def test_get_staged_schema_change_returns_the_staged_change_with_its_operations_and_no_apply_time(
        self, db: InfrahubDatabase, staged_twice: StagedTwice
    ) -> None:
        state = await build_schema_change_repository(db=db).get_staged_schema_change(branch=BRANCH_NAME)

        assert state is not None
        assert (
            state.schema_change.uuid,
            state.schema_change.status,
            state.schema_change.version,
            state.schema_change.created_at,
            state.schema_change.created_by,
        ) == (
            staged_twice.second.schema_change_id,
            SchemaChangeStatus.STAGED,
            None,
            staged_twice.second_at.to_string(),
            STAGING_USER_ID,
        )
        assert list(state.operations) == staged_twice.second_operations
        assert state.running_apply_started_at is None

    async def test_get_staged_schema_change_of_a_branch_without_one_returns_none(
        self, db: InfrahubDatabase, staged_twice: StagedTwice
    ) -> None:
        repository = build_schema_change_repository(db=db)

        assert await repository.get_staged_schema_change(branch=BRANCH_WITHOUT_SCHEMA_CHANGE) is None


async def test_get_staged_schema_change_ignores_the_schema_changes_that_are_not_staged(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)
    await store_applied_schema_change(
        repository=repository, branch=BRANCH_NAME, operations=build_seeded_operations(nbr_operations=1), version=1
    )
    await repository.create_schema_change(
        branch=BRANCH_NAME,
        operations=build_seeded_operations(nbr_operations=1),
        at=Timestamp(),
        user_id=SYSTEM_USER_ID,
        source=SchemaChangeSource.USER,
    )

    assert await repository.get_staged_schema_change(branch=BRANCH_NAME) is None


VERSION_DEFAULT_BRANCH_NAME = "main"
VERSION_BRANCH_NAME = "staged-version"
VERSION_BRANCH_WITHOUT_HASH = "staged-version-without-hash"
VERSION_DELETING_BRANCH = "staged-version-deleting"
VERSION_MISSING_BRANCH = "staged-version-missing"
DEFAULT_BRANCH_MAIN_HASH = "1c7e9a03d5b84f62a0e3b9d81f47c256"
BRANCH_MAIN_HASH = "8f2b6d0c41a9e7355be1c0d47a96f213"


@dataclass(frozen=True)
class StagedVersions:
    first_schema_change_id: str
    second_schema_change_id: str
    """The staged schema change that replaced the first one on the branch."""


@pytest.fixture(scope="class")
async def staged_versions(db: InfrahubDatabase, empty_database_scope_class: None) -> StagedVersions:
    """Store the default branch, a branch staged twice, a branch with no schema hash, and a branch being deleted."""
    for branch in (
        Branch(
            name=VERSION_DEFAULT_BRANCH_NAME,
            is_default=True,
            schema_hash=SchemaBranchHash(main=DEFAULT_BRANCH_MAIN_HASH),
        ),
        Branch(name=VERSION_BRANCH_NAME, schema_hash=SchemaBranchHash(main=BRANCH_MAIN_HASH)),
        Branch(name=VERSION_BRANCH_WITHOUT_HASH),
        Branch(name=VERSION_DELETING_BRANCH, schema_hash=SchemaBranchHash(main=BRANCH_MAIN_HASH)),
    ):
        await branch.save(db=db)
    repository = build_schema_change_repository(db=db)
    staged_ids: list[str] = []
    for first_position in (0, 10):
        staged = await repository.stage_schema_change(
            branch=VERSION_BRANCH_NAME,
            operations=_staged_operations(first_position=first_position),
            at=Timestamp(),
            user_id=SYSTEM_USER_ID,
        )
        assert staged is not None
        staged_ids.append(staged.schema_change_id)
    deleting = await repository.stage_schema_change(
        branch=VERSION_DELETING_BRANCH,
        operations=_staged_operations(first_position=0),
        at=Timestamp(),
        user_id=SYSTEM_USER_ID,
    )
    assert deleting is not None
    deleting_branch = await Branch.get_by_name(db=db, name=VERSION_DELETING_BRANCH)
    deleting_branch.status = BranchStatus.DELETING
    await deleting_branch.save(db=db)
    return StagedVersions(first_schema_change_id=staged_ids[0], second_schema_change_id=staged_ids[1])


class TestGetStagedSchemaVersion:
    async def test_version_of_a_branch_staged_twice_holds_both_hashes_and_the_second_staged_change(
        self, db: InfrahubDatabase, staged_versions: StagedVersions
    ) -> None:
        version = await build_schema_change_repository(db=db).get_staged_schema_version(
            branch=VERSION_BRANCH_NAME, default_branch=VERSION_DEFAULT_BRANCH_NAME
        )

        assert staged_versions.second_schema_change_id != staged_versions.first_schema_change_id
        assert version == StagedSchemaVersion(
            schema_hash=BRANCH_MAIN_HASH,
            default_branch_schema_hash=DEFAULT_BRANCH_MAIN_HASH,
            schema_change_id=staged_versions.second_schema_change_id,
        )

    async def test_version_of_the_default_branch_holds_its_hash_twice_and_no_staged_change(
        self, db: InfrahubDatabase, staged_versions: StagedVersions
    ) -> None:
        version = await build_schema_change_repository(db=db).get_staged_schema_version(
            branch=VERSION_DEFAULT_BRANCH_NAME, default_branch=VERSION_DEFAULT_BRANCH_NAME
        )

        assert version == StagedSchemaVersion(
            schema_hash=DEFAULT_BRANCH_MAIN_HASH,
            default_branch_schema_hash=DEFAULT_BRANCH_MAIN_HASH,
            schema_change_id=None,
        )

    async def test_version_of_a_branch_that_stores_no_schema_hash_has_no_hash(
        self, db: InfrahubDatabase, staged_versions: StagedVersions
    ) -> None:
        version = await build_schema_change_repository(db=db).get_staged_schema_version(
            branch=VERSION_BRANCH_WITHOUT_HASH, default_branch=VERSION_DEFAULT_BRANCH_NAME
        )

        assert version == StagedSchemaVersion(
            schema_hash=None, default_branch_schema_hash=DEFAULT_BRANCH_MAIN_HASH, schema_change_id=None
        )

    @pytest.mark.parametrize("branch_name", [VERSION_DELETING_BRANCH, VERSION_MISSING_BRANCH])
    async def test_version_of_a_branch_being_deleted_or_not_stored_is_refused(
        self, db: InfrahubDatabase, staged_versions: StagedVersions, branch_name: str
    ) -> None:
        repository = build_schema_change_repository(db=db)

        with pytest.raises(BranchNotFoundError, match=rf"^Branch: {branch_name} not found\.$"):
            await repository.get_staged_schema_version(branch=branch_name, default_branch=VERSION_DEFAULT_BRANCH_NAME)

        assert await repository.get_staged_schema_change(branch=VERSION_DELETING_BRANCH) is not None


async def test_staging_again_deletes_the_step_and_the_records_of_a_completed_impact(
    db: InfrahubDatabase, empty_database: None
) -> None:
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    kept = await stage_with_completed_impact(db=db, branch=OTHER_BRANCH_NAME, operations=operations)
    first = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)
    before = await read_schema_change_records(db=db)
    first_record_ids = staged_record_ids(records=before, staged=first)
    kept_before = {record_id: before[record_id] for record_id in staged_record_ids(records=before, staged=kept)}

    second = await build_schema_change_repository(db=db).stage_schema_change(
        branch=BRANCH_NAME, operations=operations, at=Timestamp(), user_id=STAGING_USER_ID
    )
    assert second is not None

    records = await read_schema_change_records(db=db)
    nbr_records_with_a_running_impact = BUILT_IMPACT_NBR_OPERATIONS + len(["schema change", "impact"])
    assert len(first_record_ids) == len(kept_before) == NBR_RECORDS_OF_A_COMPLETED_STAGED_CHANGE
    assert await count_schema_change_records(db=db, uuids=first_record_ids) == 0
    assert {record_id: record for record_id, record in records.items() if record_id in kept_before} == kept_before
    assert len(records) == len(kept_before) + nbr_records_with_a_running_impact
    assert records[second.impact_id].edges == (
        (SchemaChangeEdgeType.SCHEMA_IMPACT_HAS_SCHEMA_CHANGE.value, second.schema_change_id, ""),
    )


@dataclass(frozen=True)
class EndedApplyCase:
    name: str
    store_apply: Callable[..., Awaitable[StartedApply]]
    nbr_apply_records: int


ENDED_APPLY_CASES: list[EndedApplyCase] = [
    EndedApplyCase(
        name="refused_apply", store_apply=store_refused_apply, nbr_apply_records=NBR_RECORDS_OF_A_REFUSED_APPLY
    ),
    EndedApplyCase(
        name="failed_apply", store_apply=store_failed_apply, nbr_apply_records=NBR_RECORDS_OF_A_FAILED_APPLY
    ),
]


@pytest.mark.parametrize("case", ENDED_APPLY_CASES, ids=[case.name for case in ENDED_APPLY_CASES])
async def test_staging_again_deletes_the_applies_of_the_first_staged_change_with_their_steps_and_records(
    db: InfrahubDatabase, empty_database: None, case: EndedApplyCase
) -> None:
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    kept = await stage_with_completed_impact(db=db, branch=OTHER_BRANCH_NAME, operations=operations)
    kept_apply = await case.store_apply(db=db, branch=OTHER_BRANCH_NAME, schema_change_id=kept.schema_change_id)
    first = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)
    first_apply = await case.store_apply(db=db, branch=BRANCH_NAME, schema_change_id=first.schema_change_id)
    before = await read_schema_change_records(db=db)
    first_record_ids = [
        *staged_record_ids(records=before, staged=first),
        *apply_record_ids(records=before, started=first_apply),
    ]
    kept_before = {
        record_id: before[record_id]
        for record_id in [
            *staged_record_ids(records=before, staged=kept),
            *apply_record_ids(records=before, started=kept_apply),
        ]
    }

    await build_schema_change_repository(db=db).stage_schema_change(
        branch=BRANCH_NAME, operations=operations, at=Timestamp(), user_id=STAGING_USER_ID
    )

    records = await read_schema_change_records(db=db)
    assert (
        len(first_record_ids) == len(kept_before) == NBR_RECORDS_OF_A_COMPLETED_STAGED_CHANGE + case.nbr_apply_records
    )
    assert await count_schema_change_records(db=db, uuids=first_record_ids) == 0
    assert {record_id: record for record_id, record in records.items() if record_id in kept_before} == kept_before
    assert len(records) == len(kept_before) + BUILT_IMPACT_NBR_OPERATIONS + len(["schema change", "impact"])


@pytest.mark.parametrize("case", ENDED_APPLY_CASES, ids=[case.name for case in ENDED_APPLY_CASES])
async def test_discard_deletes_the_staged_change_with_its_operations_its_impact_and_its_ended_apply(
    db: InfrahubDatabase, empty_database: None, case: EndedApplyCase
) -> None:
    repository = build_schema_change_repository(db=db)
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    await store_applied_schema_change(repository=repository, branch=BRANCH_NAME, operations=operations, version=1)
    kept = await stage_with_completed_impact(db=db, branch=OTHER_BRANCH_NAME, operations=operations)
    await case.store_apply(db=db, branch=OTHER_BRANCH_NAME, schema_change_id=kept.schema_change_id)
    staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)
    ended_apply = await case.store_apply(db=db, branch=BRANCH_NAME, schema_change_id=staged.schema_change_id)
    before = await read_schema_change_records(db=db)
    discarded_ids = {
        *staged_record_ids(records=before, staged=staged),
        *apply_record_ids(records=before, started=ended_apply),
    }
    kept_before = {record_id: record for record_id, record in before.items() if record_id not in discarded_ids}

    discarded = await repository.discard_staged_schema_change(
        branch=BRANCH_NAME, schema_change_id=staged.schema_change_id
    )

    assert discarded is True
    assert len(discarded_ids) == NBR_RECORDS_OF_A_COMPLETED_STAGED_CHANGE + case.nbr_apply_records
    assert await read_schema_change_records(db=db) == kept_before
    assert sorted(
        (record.properties["branch"], record.properties["status"])
        for record in kept_before.values()
        if record.label == "SchemaChange"
    ) == [(BRANCH_NAME, "applied"), (OTHER_BRANCH_NAME, "staged")]


@dataclass(frozen=True)
class StagedOnEveryBranch:
    replaced_id: str
    """A schema change of the branch that a new staging replaced."""

    applied_id: str
    """An applied schema change of the branch."""

    other_branch_id: str
    """The schema change staged on another branch."""

    before: dict[str, StoredSchemaChangeRecord]
    """Every record, before any discard."""


@dataclass(frozen=True)
class NotStagedOnTheBranchCase:
    name: str
    schema_change_id: Callable[[StagedOnEveryBranch], str]
    """The schema change that the discard of the branch names."""


NOT_STAGED_ON_THE_BRANCH_CASES: list[NotStagedOnTheBranchCase] = [
    NotStagedOnTheBranchCase(name="replaced", schema_change_id=lambda staged: staged.replaced_id),
    NotStagedOnTheBranchCase(name="applied", schema_change_id=lambda staged: staged.applied_id),
    NotStagedOnTheBranchCase(name="staged-on-another-branch", schema_change_id=lambda staged: staged.other_branch_id),
]


@pytest.fixture(scope="class")
async def staged_on_every_branch(db: InfrahubDatabase, empty_database_scope_class: None) -> StagedOnEveryBranch:
    """Store an applied and a replaced schema change and a staged one on the branch, and a staged one on another branch."""
    repository = build_schema_change_repository(db=db)
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    applied = await store_applied_schema_change(
        repository=repository, branch=BRANCH_NAME, operations=operations, version=1
    )
    replaced = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)
    await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)
    other_branch = await stage_with_completed_impact(db=db, branch=OTHER_BRANCH_NAME, operations=operations)
    return StagedOnEveryBranch(
        replaced_id=replaced.schema_change_id,
        applied_id=applied.schema_change_id,
        other_branch_id=other_branch.schema_change_id,
        before=await read_schema_change_records(db=db),
    )


class TestDiscardOfASchemaChangeThatIsNotTheStagedOneOfTheBranch:
    """Every case deletes nothing, so the cases share the records of one fixture."""

    @pytest.mark.parametrize(
        "case", NOT_STAGED_ON_THE_BRANCH_CASES, ids=[case.name for case in NOT_STAGED_ON_THE_BRANCH_CASES]
    )
    async def test_discard_deletes_nothing(
        self, db: InfrahubDatabase, staged_on_every_branch: StagedOnEveryBranch, case: NotStagedOnTheBranchCase
    ) -> None:
        discarded = await build_schema_change_repository(db=db).discard_staged_schema_change(
            branch=BRANCH_NAME, schema_change_id=case.schema_change_id(staged_on_every_branch)
        )

        assert discarded is False
        assert await read_schema_change_records(db=db) == staged_on_every_branch.before


async def test_discard_that_waits_for_the_completion_of_the_impact_deletes_its_step_and_records(
    db: InfrahubDatabase, empty_database: None
) -> None:
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    staged = await build_schema_change_repository(db=db).stage_schema_change(
        branch=BRANCH_NAME, operations=operations, at=Timestamp(), user_id=STAGING_USER_ID
    )
    assert staged is not None

    async with db.start_session() as holding_db, db.start_session() as waiting_db:
        async with holding_db.start_transaction() as completing_db:
            completed = await complete_staged_impact(db=completing_db, staged=staged, operations=operations)
            waiting = asyncio.create_task(
                build_schema_change_repository(db=waiting_db).discard_staged_schema_change(
                    branch=BRANCH_NAME, schema_change_id=staged.schema_change_id
                )
            )
            await wait_for_a_blocked_transaction(db=db)
        discarded = await asyncio.wait_for(waiting, timeout=WAITING_WRITE_DEADLINE_SECONDS)

    assert (completed, discarded) == (True, True)
    assert await read_schema_change_records(db=db) == {}


async def test_discard_that_waits_for_the_staged_change_to_be_applied_deletes_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)
    started = await start_apply_of_staged_schema_change(
        db=db, branch=BRANCH_NAME, schema_change_id=staged.schema_change_id
    )
    before = await read_schema_change_records(db=db)
    impact_ids = set(staged_record_ids(records=before, staged=staged)) - {
        staged.schema_change_id,
        *before[staged.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value),
    }

    async with db.start_session() as holding_db, db.start_session() as waiting_db:
        async with holding_db.start_transaction() as applying_db:
            applied = await build_schema_change_repository(db=applying_db).mark_staged_applied(
                application_id=started.application_id,
                version=1,
                parent_id=None,
                applied_at=Timestamp(),
                user_id=SYSTEM_USER_ID,
            )
            waiting = asyncio.create_task(
                build_schema_change_repository(db=waiting_db).discard_staged_schema_change(
                    branch=BRANCH_NAME, schema_change_id=staged.schema_change_id
                )
            )
            await wait_for_a_blocked_transaction(db=db)
        discarded = await asyncio.wait_for(waiting, timeout=WAITING_WRITE_DEADLINE_SECONDS)

    records = await read_schema_change_records(db=db)
    assert (applied, discarded) == (True, False)
    assert sorted(records) == sorted(set(before) - impact_ids)
    assert records[staged.schema_change_id].properties["status"] == "applied"


async def test_staging_again_that_waits_for_the_staged_change_to_be_applied_keeps_the_applied_schema_change(
    db: InfrahubDatabase, empty_database: None
) -> None:
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)
    started = await start_apply_of_staged_schema_change(
        db=db, branch=BRANCH_NAME, schema_change_id=staged.schema_change_id
    )
    before = await read_schema_change_records(db=db)
    impact_ids = set(staged_record_ids(records=before, staged=staged)) - {
        staged.schema_change_id,
        *before[staged.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value),
    }

    async with db.start_session() as holding_db, db.start_session() as waiting_db:
        async with holding_db.start_transaction() as applying_db:
            applied = await build_schema_change_repository(db=applying_db).mark_staged_applied(
                application_id=started.application_id,
                version=1,
                parent_id=None,
                applied_at=Timestamp(),
                user_id=SYSTEM_USER_ID,
            )
            waiting = asyncio.create_task(
                build_schema_change_repository(db=waiting_db).stage_schema_change(
                    branch=BRANCH_NAME, operations=operations, at=Timestamp(), user_id=STAGING_USER_ID
                )
            )
            await wait_for_a_blocked_transaction(db=db)
        staged_again = await asyncio.wait_for(waiting, timeout=WAITING_WRITE_DEADLINE_SECONDS)
    assert staged_again is not None

    records = await read_schema_change_records(db=db)
    assert applied is True
    assert set(before) - set(records) == impact_ids
    assert records[staged.schema_change_id].properties["status"] == "applied"
    assert records[staged_again.schema_change_id].properties["status"] == "staged"
    assert len(records) == len(before) - len(impact_ids) + BUILT_IMPACT_NBR_OPERATIONS + len(
        ["schema change", "impact"]
    )


async def test_replace_with_upgrade_schema_change_keeps_the_staged_change_with_its_operations_and_its_impact(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)
    applied = await store_applied_schema_change(
        repository=repository, branch=BRANCH_NAME, operations=build_seeded_operations(nbr_operations=1), version=1
    )
    staged = await stage_with_completed_impact(
        db=db, branch=BRANCH_NAME, operations=build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    )
    before = await read_schema_change_records(db=db)
    staged_before = {record_id: before[record_id] for record_id in staged_record_ids(records=before, staged=staged)}

    created_ids = await repository.replace_with_upgrade_schema_change(
        branch=BRANCH_NAME,
        operation_groups=[[UPGRADE_REMOVAL]],
        version=UPGRADE_VERSION,
        parent_id=None,
        at=Timestamp(),
    )

    records = await read_schema_change_records(db=db)
    assert len(staged_before) == NBR_RECORDS_OF_A_COMPLETED_STAGED_CHANGE
    assert {record_id: record for record_id, record in records.items() if record_id in staged_before} == staged_before
    assert applied.schema_change_id in before
    assert applied.schema_change_id not in records
    assert len(created_ids) == 1
    assert len(records) == len(staged_before) + len(["upgrade schema change", "operation"])


THIRD_BRANCH_NAME = "third-branch"
NEVER_APPLIED_BRANCH_NAME = "never-applied"
BRANCH_SCHEMA_CHANGED_AT = Timestamp("2026-03-02T09:00:00.000000Z")
REFUSAL_TEXT = "1 validation did not pass: 12 nodes of DcimDevice fail node.attribute.optional.update on serial"
STOPPED_APPLY_ERROR = "The worker that ran the apply stopped before the apply ended."


@dataclass(frozen=True)
class StartedApplies:
    operations: list[SchemaOperation]
    staged: StagedSchemaChange
    refused: StartedApply
    """An apply of the staged change of the branch that was refused before the running one started."""

    started: StartedApply
    """The apply of the staged change of the branch, whose step holds one waiting migration record."""

    at: Timestamp
    other_staged: StagedSchemaChange
    other_started: StartedApply
    """The apply of the staged change of the other branch, whose step holds one applied migration record."""

    other_at: Timestamp
    before: dict[str, StoredSchemaChangeRecord]
    """Every record once the applies are started."""


@pytest.fixture(scope="class")
async def started_applies(db: InfrahubDatabase, empty_database_scope_class: None) -> StartedApplies:
    """Start an apply on two branches, the first after a refused one.

    A third branch holds a refused apply, and a fourth a staged change with no apply.
    """
    repository = build_schema_change_repository(db=db)
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)
    other_staged = await stage_with_completed_impact(db=db, branch=OTHER_BRANCH_NAME, operations=operations)
    third_staged = await stage_with_completed_impact(db=db, branch=THIRD_BRANCH_NAME, operations=operations)
    await stage_with_completed_impact(db=db, branch=NEVER_APPLIED_BRANCH_NAME, operations=operations)
    await store_refused_apply(db=db, branch=THIRD_BRANCH_NAME, schema_change_id=third_staged.schema_change_id)
    refused_before_start = await store_refused_apply(
        db=db, branch=BRANCH_NAME, schema_change_id=staged.schema_change_id
    )
    at = Timestamp()
    started = await repository.start_staged_apply(
        schema_change_id=staged.schema_change_id,
        branch=BRANCH_NAME,
        at=at,
        branch_schema_changed_at=BRANCH_SCHEMA_CHANGED_AT,
        user_id=STAGING_USER_ID,
    )
    other_at = Timestamp()
    other_started = await repository.start_staged_apply(
        schema_change_id=other_staged.schema_change_id,
        branch=OTHER_BRANCH_NAME,
        at=other_at,
        branch_schema_changed_at=None,
        user_id=STAGING_USER_ID,
    )
    assert started is not None
    assert other_started is not None
    await repository.create_migration_records(step_id=started.step_id, migrations=[attribute_migration()])
    await repository.create_migration_records(step_id=other_started.step_id, migrations=[attribute_migration()])
    await repository.set_migration_records_status(
        step_id=other_started.step_id,
        positions=[0],
        status=SchemaChangeMigrationStatus.APPLIED,
        nbr_migrations_executed=1,
        errors=[],
    )
    return StartedApplies(
        operations=operations,
        staged=staged,
        refused=refused_before_start,
        started=started,
        at=at,
        other_staged=other_staged,
        other_started=other_started,
        other_at=other_at,
        before=await read_schema_change_records(db=db),
    )


class TestStartStagedApply:
    """Reads two started applies; no test of the class changes a record."""

    async def test_start_staged_apply_creates_a_running_application_with_one_running_step_of_the_staged_change(
        self, started_applies: StartedApplies
    ) -> None:
        started = started_applies.started
        at = started_applies.at.to_string()
        records = started_applies.before

        assert started.schema_change_id == started_applies.staged.schema_change_id
        assert records[started.application_id].properties == {
            "uuid": started.application_id,
            "target_branch": BRANCH_NAME,
            "application_type": "apply",
            "status": "running",
            "at": at,
            "branch_schema_changed_at": BRANCH_SCHEMA_CHANGED_AT.to_string(),
            "created_at": at,
            "created_by": STAGING_USER_ID,
            "updated_at": at,
            "updated_by": STAGING_USER_ID,
        }
        assert records[started.step_id].properties == {
            "uuid": started.step_id,
            "position": 0,
            "direction": "direct",
            "status": "running",
            "at": at,
            "summary": records[started.schema_change_id].properties["summary"],
            "source_schema_change_id": started.schema_change_id,
            "left_out_operations": "[]",
            "created_at": at,
            "updated_at": at,
        }
        assert records[started.schema_change_id].properties["summary"] == "testcar_color_update_and_2_more"
        assert records[started.application_id].edges == (
            (SchemaChangeEdgeType.SCHEMA_APPLICATION_HAS_STEP.value, started.step_id, ""),
        )
        impact_step_ids = records[started_applies.staged.impact_id].peers(
            SchemaChangeEdgeType.SCHEMA_IMPACT_HAS_STEP.value
        )
        assert len(impact_step_ids) == 1
        assert sorted(records[started.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_STEP.value)) == (
            sorted([*impact_step_ids, started_applies.refused.step_id, started.step_id])
        )
        assert records[started.schema_change_id].properties["status"] == "staged"
        assert "version" not in records[started.schema_change_id].properties

    async def test_start_staged_apply_without_a_schema_change_time_of_the_branch_stores_none(
        self, started_applies: StartedApplies
    ) -> None:
        application = started_applies.before[started_applies.other_started.application_id]

        assert "branch_schema_changed_at" not in application.properties

    async def test_get_staged_schema_change_returns_the_time_of_the_running_apply(
        self, db: InfrahubDatabase, started_applies: StartedApplies
    ) -> None:
        repository = build_schema_change_repository(db=db)

        staged = await repository.get_staged_schema_change(branch=BRANCH_NAME)
        refused = await repository.get_staged_schema_change(branch=THIRD_BRANCH_NAME)

        assert staged is not None
        assert refused is not None
        assert staged.running_apply_started_at == started_applies.at
        assert refused.running_apply_started_at is None

    async def test_discard_while_the_apply_runs_deletes_nothing(
        self, db: InfrahubDatabase, started_applies: StartedApplies
    ) -> None:
        discarded = await build_schema_change_repository(db=db).discard_staged_schema_change(
            branch=BRANCH_NAME, schema_change_id=started_applies.staged.schema_change_id
        )

        assert discarded is False
        assert await read_schema_change_records(db=db) == started_applies.before

    async def test_staging_while_the_apply_runs_returns_no_ids_and_writes_nothing(
        self, db: InfrahubDatabase, started_applies: StartedApplies
    ) -> None:
        staged = await build_schema_change_repository(db=db).stage_schema_change(
            branch=BRANCH_NAME, operations=started_applies.operations, at=Timestamp(), user_id=STAGING_USER_ID
        )

        assert staged is None
        assert await read_schema_change_records(db=db) == started_applies.before

    async def test_recalculation_while_the_apply_runs_returns_no_impact_and_writes_nothing(
        self, db: InfrahubDatabase, started_applies: StartedApplies
    ) -> None:
        impact_id = await build_schema_change_impact_repository(db=db).replace_staged_impact_for_recalculation(
            branch=BRANCH_NAME,
            schema_change_id=started_applies.staged.schema_change_id,
            at=Timestamp(),
            user_id=STAGING_USER_ID,
        )

        assert impact_id is None
        assert await read_schema_change_records(db=db) == started_applies.before

    @pytest.mark.parametrize(
        "branch",
        [
            pytest.param(BRANCH_NAME, id="while_an_apply_of_it_runs"),
            pytest.param(THIRD_BRANCH_NAME, id="on_another_branch_than_the_one_it_is_staged_on"),
        ],
    )
    async def test_start_staged_apply_of_a_staged_change_starts_nothing(
        self, db: InfrahubDatabase, started_applies: StartedApplies, branch: str
    ) -> None:
        started = await build_schema_change_repository(db=db).start_staged_apply(
            schema_change_id=started_applies.staged.schema_change_id,
            branch=branch,
            at=Timestamp(),
            branch_schema_changed_at=None,
            user_id=STAGING_USER_ID,
        )

        assert started is None
        assert await read_schema_change_records(db=db) == started_applies.before

    async def test_list_running_staged_applies_of_a_branch_returns_its_running_apply(
        self, db: InfrahubDatabase, started_applies: StartedApplies
    ) -> None:
        repository = build_schema_change_repository(db=db)

        running = await repository.list_running_staged_applies(branch=BRANCH_NAME)
        refused = await repository.list_running_staged_applies(branch=THIRD_BRANCH_NAME)
        never_applied = await repository.list_running_staged_applies(branch=NEVER_APPLIED_BRANCH_NAME)

        assert running == [
            RunningStagedApply(
                branch=BRANCH_NAME,
                schema_change_id=started_applies.staged.schema_change_id,
                application_id=started_applies.started.application_id,
                step_id=started_applies.started.step_id,
                started_at=started_applies.at,
                at=started_applies.at,
                branch_schema_changed_at=BRANCH_SCHEMA_CHANGED_AT,
                has_unfinished_migration=True,
            )
        ]
        assert (refused, never_applied) == ([], [])

    async def test_list_running_staged_applies_of_every_branch_returns_them_in_the_order_of_the_branches(
        self, db: InfrahubDatabase, started_applies: StartedApplies
    ) -> None:
        running = await build_schema_change_repository(db=db).list_running_staged_applies(branch=None)

        assert running == [
            RunningStagedApply(
                branch=BRANCH_NAME,
                schema_change_id=started_applies.staged.schema_change_id,
                application_id=started_applies.started.application_id,
                step_id=started_applies.started.step_id,
                started_at=started_applies.at,
                at=started_applies.at,
                branch_schema_changed_at=BRANCH_SCHEMA_CHANGED_AT,
                has_unfinished_migration=True,
            ),
            RunningStagedApply(
                branch=OTHER_BRANCH_NAME,
                schema_change_id=started_applies.other_staged.schema_change_id,
                application_id=started_applies.other_started.application_id,
                step_id=started_applies.other_started.step_id,
                started_at=started_applies.other_at,
                at=started_applies.other_at,
                branch_schema_changed_at=None,
                has_unfinished_migration=False,
            ),
        ]


async def test_replacement_of_the_impact_by_the_apply_itself_creates_a_waiting_impact(
    db: InfrahubDatabase, empty_database: None
) -> None:
    staged = await stage_with_completed_impact(
        db=db, branch=BRANCH_NAME, operations=build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    )
    await start_apply_of_staged_schema_change(db=db, branch=BRANCH_NAME, schema_change_id=staged.schema_change_id)

    impact_id = await build_schema_change_impact_repository(db=db).replace_staged_impact_for_apply(
        branch=BRANCH_NAME,
        schema_change_id=staged.schema_change_id,
        at=Timestamp(),
        user_id=STAGING_USER_ID,
    )

    records = await read_schema_change_records(db=db)
    assert impact_id is not None
    assert staged.impact_id not in records
    assert records[impact_id].properties["status"] == "waiting"


async def test_start_of_the_update_sets_the_timestamp_of_the_step_and_keeps_the_start_of_the_application(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)
    staged = await stage_with_completed_impact(
        db=db, branch=BRANCH_NAME, operations=build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    )
    started_at = Timestamp("2026-03-02T09:00:00.000000Z")
    update_at = Timestamp("2026-03-02T09:05:00.000000Z")
    started = await repository.start_staged_apply(
        schema_change_id=staged.schema_change_id,
        branch=BRANCH_NAME,
        at=started_at,
        branch_schema_changed_at=None,
        user_id=STAGING_USER_ID,
    )
    assert started is not None

    is_set = await repository.set_staged_apply_update_at(application_id=started.application_id, at=update_at)

    records = await read_schema_change_records(db=db)
    assert is_set is True
    assert records[started.step_id].properties["at"] == update_at.to_string()
    assert records[started.application_id].properties["at"] == started_at.to_string()
    assert await repository.list_running_staged_applies(branch=BRANCH_NAME) == [
        RunningStagedApply(
            branch=BRANCH_NAME,
            schema_change_id=staged.schema_change_id,
            application_id=started.application_id,
            step_id=started.step_id,
            started_at=started_at,
            at=update_at,
            branch_schema_changed_at=None,
            has_unfinished_migration=False,
        )
    ]
    staged_state = await repository.get_staged_schema_change(branch=BRANCH_NAME)
    assert staged_state is not None
    assert staged_state.running_apply_started_at == started_at


async def test_start_of_the_update_of_an_apply_that_ended_writes_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)
    staged = await stage_with_completed_impact(
        db=db, branch=BRANCH_NAME, operations=build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    )
    refused = await store_refused_apply(db=db, branch=BRANCH_NAME, schema_change_id=staged.schema_change_id)
    before = await read_schema_change_records(db=db)

    is_set = await repository.set_staged_apply_update_at(application_id=refused.application_id, at=Timestamp())

    assert is_set is False
    assert await read_schema_change_records(db=db) == before


async def test_start_staged_apply_of_an_applied_schema_change_starts_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)
    applied = await store_applied_schema_change(
        repository=repository, branch=BRANCH_NAME, operations=build_seeded_operations(nbr_operations=1), version=1
    )
    before = await read_schema_change_records(db=db)

    started = await repository.start_staged_apply(
        schema_change_id=applied.schema_change_id,
        branch=BRANCH_NAME,
        at=Timestamp(),
        branch_schema_changed_at=None,
        user_id=STAGING_USER_ID,
    )

    assert started is None
    assert await read_schema_change_records(db=db) == before


def _changed_records(
    *, before: Mapping[str, StoredSchemaChangeRecord], after: Mapping[str, StoredSchemaChangeRecord]
) -> dict[str, dict[str, object]]:
    """Return, for each record that both hold and that differs, the properties whose value changed or was added."""
    return {
        record_id: {
            name: value
            for name, value in after[record_id].properties.items()
            if before[record_id].properties.get(name) != value
        }
        for record_id in before
        if record_id in after and before[record_id].properties != after[record_id].properties
    }


async def _start_apply_with_a_migration_record_of_each_status(
    *, db: InfrahubDatabase, branch: str, schema_change_id: str
) -> StartedApply:
    """Start an apply whose step holds an applied, a failed, a running and a waiting migration record, at these positions."""
    repository = build_schema_change_repository(db=db)
    started = await start_apply_of_staged_schema_change(db=db, branch=branch, schema_change_id=schema_change_id)
    statuses = [
        SchemaChangeMigrationStatus.APPLIED,
        SchemaChangeMigrationStatus.FAILED,
        SchemaChangeMigrationStatus.RUNNING,
        SchemaChangeMigrationStatus.WAITING,
    ]
    await repository.create_migration_records(
        step_id=started.step_id,
        migrations=[attribute_migration(field_name=f"field{position}") for position in range(len(statuses))],
    )
    for position, status in enumerate(statuses[:-1]):
        await repository.set_migration_records_status(
            step_id=started.step_id,
            positions=[position],
            status=status,
            nbr_migrations_executed=None,
            errors=[MIGRATION_ERROR] if status == SchemaChangeMigrationStatus.FAILED else [],
        )
    return started


def _migration_records_by_position(
    *, records: Mapping[str, StoredSchemaChangeRecord], step_id: str
) -> list[tuple[object, object, object]]:
    """Return the position, the status and the errors of each migration record of a step, in the order of position."""
    migration_ids = records[step_id].peers(SchemaChangeEdgeType.SCHEMA_STEP_HAS_MIGRATION.value)
    return sorted(
        (
            records[migration_id].properties["position"],
            records[migration_id].properties["status"],
            records[migration_id].properties.get("errors", []),
        )
        for migration_id in migration_ids
    )


REFUSED_APPLY_BRANCH_NAME = "refused-apply"
FAILED_UPDATE_BRANCH_NAME = "failed-update"
STOPPED_WORKER_BRANCH_NAME = "stopped-worker"
UNENDED_APPLY_BRANCH_NAME = "unended-apply"
"""Its apply is never ended, so every test can compare the records of another apply with it."""


class MarkApplyFailed(Protocol):
    def __call__(
        self, repository: SchemaChangeRepository, /, *, application_id: str, error: str, user_id: str
    ) -> Awaitable[bool]: ...


@dataclass(frozen=True)
class FailedApplyCase:
    name: str
    branch: str
    mark_failed: MarkApplyFailed
    error: str


FAILED_APPLY_CASES: list[FailedApplyCase] = [
    FailedApplyCase(
        name="apply_whose_update_failed",
        branch=FAILED_UPDATE_BRANCH_NAME,
        mark_failed=SchemaChangeRepository.mark_staged_failed,
        error=FAILURE_ERROR,
    ),
    FailedApplyCase(
        name="apply_whose_worker_stopped",
        branch=STOPPED_WORKER_BRANCH_NAME,
        mark_failed=SchemaChangeRepository.mark_stopped_apply_failed,
        error=STOPPED_APPLY_ERROR,
    ),
]


class TestEndOfARunningApply:
    """Ends the running apply of a branch at most once in each test; the apply of one branch is never ended."""

    @pytest.fixture(scope="class")
    async def running_applies(self, db: InfrahubDatabase, empty_database_scope_class: None) -> dict[str, StartedApply]:
        """Start an apply whose step holds a migration record of each status on each branch, keyed by branch."""
        operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
        applies: dict[str, StartedApply] = {}
        for branch in [
            REFUSED_APPLY_BRANCH_NAME,
            FAILED_UPDATE_BRANCH_NAME,
            STOPPED_WORKER_BRANCH_NAME,
            UNENDED_APPLY_BRANCH_NAME,
        ]:
            staged = await stage_with_completed_impact(db=db, branch=branch, operations=operations)
            applies[branch] = await _start_apply_with_a_migration_record_of_each_status(
                db=db, branch=branch, schema_change_id=staged.schema_change_id
            )
        return applies

    async def test_mark_staged_refused_sets_the_application_to_refused_and_its_step_to_not_reached(
        self, db: InfrahubDatabase, running_applies: dict[str, StartedApply]
    ) -> None:
        started = running_applies[REFUSED_APPLY_BRANCH_NAME]
        before = await read_schema_change_records(db=db)

        refused = await build_schema_change_repository(db=db).mark_staged_refused(
            application_id=started.application_id, text=REFUSAL_TEXT, user_id=STAGING_USER_ID
        )

        records = await read_schema_change_records(db=db)
        changed = _changed_records(before=before, after=records)
        updated_at = records[started.application_id].properties["updated_at"]
        assert refused is True
        assert sorted(records) == sorted(before)
        assert changed == {
            started.application_id: {
                "status": "refused",
                "error": REFUSAL_TEXT,
                "updated_at": updated_at,
                "updated_by": STAGING_USER_ID,
            },
            started.step_id: {"status": "not_reached", "updated_at": updated_at},
        }
        assert "error" not in records[started.step_id].properties

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILED_APPLY_CASES])
    async def test_a_failed_apply_sets_the_application_and_its_step_to_failed_and_closes_the_migration_records(
        self, db: InfrahubDatabase, running_applies: dict[str, StartedApply], case: FailedApplyCase
    ) -> None:
        repository = build_schema_change_repository(db=db)
        started = running_applies[case.branch]
        unended = running_applies[UNENDED_APPLY_BRANCH_NAME]
        before = await read_schema_change_records(db=db)

        failed = await case.mark_failed(
            repository, application_id=started.application_id, error=case.error, user_id=STAGING_USER_ID
        )

        records = await read_schema_change_records(db=db)
        changed = _changed_records(before=before, after=records)
        updated_at = records[started.application_id].properties["updated_at"]
        migration_ids = records[started.step_id].peers(SchemaChangeEdgeType.SCHEMA_STEP_HAS_MIGRATION.value)
        assert failed is True
        assert sorted(records) == sorted(before)
        assert {record_id: change for record_id, change in changed.items() if record_id not in migration_ids} == {
            started.application_id: {
                "status": "failed",
                "error": case.error,
                "updated_at": updated_at,
                "updated_by": STAGING_USER_ID,
            },
            started.step_id: {"status": "failed", "error": case.error, "updated_at": updated_at},
        }
        assert _migration_records_by_position(records=records, step_id=started.step_id) == [
            (0, "rolled_back", []),
            (1, "failed", [MIGRATION_ERROR]),
            (2, "failed", [case.error]),
            (3, "cancelled", []),
        ]
        assert _migration_records_by_position(records=records, step_id=unended.step_id) == [
            (0, "applied", []),
            (1, "failed", [MIGRATION_ERROR]),
            (2, "running", []),
            (3, "waiting", []),
        ]
        assert records[started.schema_change_id].properties["status"] == "staged"
        assert await repository.list_running_staged_applies(branch=case.branch) == []

    async def test_mark_staged_applied_with_a_parent_that_is_not_stored_returns_false_and_writes_nothing(
        self, db: InfrahubDatabase, running_applies: dict[str, StartedApply]
    ) -> None:
        before = await read_schema_change_records(db=db)

        applied = await build_schema_change_repository(db=db).mark_staged_applied(
            application_id=running_applies[UNENDED_APPLY_BRANCH_NAME].application_id,
            version=2,
            parent_id=MISSING_RECORD_ID,
            applied_at=Timestamp(),
            user_id=STAGING_USER_ID,
        )

        assert applied is False
        assert await read_schema_change_records(db=db) == before


async def test_mark_staged_applied_sets_the_schema_change_its_step_and_its_application_to_applied_and_deletes_the_impact(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    parent = await store_applied_schema_change(
        repository=repository, branch=BRANCH_NAME, operations=operations, version=1
    )
    staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)
    await store_refused_apply(db=db, branch=BRANCH_NAME, schema_change_id=staged.schema_change_id)
    applied_at = Timestamp()
    started = await repository.start_staged_apply(
        schema_change_id=staged.schema_change_id,
        branch=BRANCH_NAME,
        at=applied_at,
        branch_schema_changed_at=None,
        user_id=SYSTEM_USER_ID,
    )
    assert started is not None
    kept = await stage_with_completed_impact(db=db, branch=OTHER_BRANCH_NAME, operations=operations)
    before = await read_schema_change_records(db=db)
    operation_ids = before[staged.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value)
    impact_ids = set(staged_record_ids(records=before, staged=staged)) - {staged.schema_change_id, *operation_ids}

    applied = await repository.mark_staged_applied(
        application_id=started.application_id,
        version=2,
        parent_id=parent.schema_change_id,
        applied_at=applied_at,
        user_id=STAGING_USER_ID,
    )

    records = await read_schema_change_records(db=db)
    changed = _changed_records(before=before, after=records)
    updated_at = records[staged.schema_change_id].properties["updated_at"]
    nbr_impact_records = NBR_RECORDS_OF_A_COMPLETED_STAGED_CHANGE - BUILT_IMPACT_NBR_OPERATIONS - len(["schema change"])
    assert applied is True
    assert len(impact_ids) == nbr_impact_records
    assert set(before) - set(records) == impact_ids
    assert sorted(set(records) - set(before)) == []
    assert changed == {
        staged.schema_change_id: {
            "status": "applied",
            "version": 2,
            "applied_at": applied_at.to_string(),
            "updated_at": updated_at,
            "updated_by": STAGING_USER_ID,
        },
        started.application_id: {"status": "applied", "updated_at": updated_at, "updated_by": STAGING_USER_ID},
        started.step_id: {"status": "applied", "updated_at": updated_at},
    }
    assert records[staged.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_PARENT.value) == [
        parent.schema_change_id
    ]
    assert records[staged.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value) == (
        operation_ids
    )
    assert await repository.get_staged_schema_change(branch=BRANCH_NAME) is None
    assert await repository.get_highest_applied_version(branch=BRANCH_NAME) == AppliedSchemaChangeVersion(
        schema_change_id=staged.schema_change_id, version=2
    )
    assert kept.impact_id in records


@dataclass(frozen=True)
class EndedApplyWriteCase:
    name: str
    end_apply: Callable[[SchemaChangeRepository, str], Awaitable[bool]]
    """Ends the application of this ID as the case names it, and returns whether it wrote."""


ENDED_APPLY_WRITE_CASES: list[EndedApplyWriteCase] = [
    EndedApplyWriteCase(
        name="applied",
        end_apply=lambda repository, application_id: repository.mark_staged_applied(
            application_id=application_id, version=1, parent_id=None, applied_at=Timestamp(), user_id=STAGING_USER_ID
        ),
    ),
    EndedApplyWriteCase(
        name="refused",
        end_apply=lambda repository, application_id: repository.mark_staged_refused(
            application_id=application_id, text=REFUSAL_TEXT, user_id=STAGING_USER_ID
        ),
    ),
    EndedApplyWriteCase(
        name="failed",
        end_apply=lambda repository, application_id: repository.mark_staged_failed(
            application_id=application_id, error=FAILURE_ERROR, user_id=STAGING_USER_ID
        ),
    ),
    EndedApplyWriteCase(
        name="failed_after_its_worker_stopped",
        end_apply=lambda repository, application_id: repository.mark_stopped_apply_failed(
            application_id=application_id, error=STOPPED_APPLY_ERROR, user_id=STAGING_USER_ID
        ),
    ),
]


class TestEndOfAnApplyThatIsNotRunning:
    """Ends an apply that was refused, and the load of an applied schema change; every write is expected to change nothing."""

    @pytest.fixture(scope="class")
    async def application_ids(self, db: InfrahubDatabase, empty_database_scope_class: None) -> dict[str, str]:
        repository = build_schema_change_repository(db=db)
        operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
        staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)
        refused = await store_refused_apply(db=db, branch=BRANCH_NAME, schema_change_id=staged.schema_change_id)
        load = await repository.create_schema_change(
            branch=OTHER_BRANCH_NAME,
            operations=operations,
            at=Timestamp(),
            user_id=SYSTEM_USER_ID,
            source=SchemaChangeSource.USER,
        )
        return {
            "refused_apply": refused.application_id,
            "running_load": load.application_id,
            "application_that_is_not_stored": MISSING_RECORD_ID,
        }

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in ENDED_APPLY_WRITE_CASES])
    @pytest.mark.parametrize("application", ["refused_apply", "running_load", "application_that_is_not_stored"])
    async def test_end_of_an_application_that_is_not_a_running_apply_returns_false_and_writes_nothing(
        self, db: InfrahubDatabase, application_ids: dict[str, str], application: str, case: EndedApplyWriteCase
    ) -> None:
        before = await read_schema_change_records(db=db)

        written = await case.end_apply(build_schema_change_repository(db=db), application_ids[application])

        assert written is False
        assert await read_schema_change_records(db=db) == before


async def test_start_staged_apply_that_waits_for_a_discard_starts_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)

    async with db.start_session() as holding_db, db.start_session() as waiting_db:
        async with holding_db.start_transaction() as discarding_db:
            discarded = await build_schema_change_repository(db=discarding_db).discard_staged_schema_change(
                branch=BRANCH_NAME, schema_change_id=staged.schema_change_id
            )
            waiting = asyncio.create_task(
                build_schema_change_repository(db=waiting_db).start_staged_apply(
                    schema_change_id=staged.schema_change_id,
                    branch=BRANCH_NAME,
                    at=Timestamp(),
                    branch_schema_changed_at=None,
                    user_id=STAGING_USER_ID,
                )
            )
            await wait_for_a_blocked_transaction(db=db)
        started = await asyncio.wait_for(waiting, timeout=WAITING_WRITE_DEADLINE_SECONDS)

    assert (discarded, started) == (True, None)
    assert await read_schema_change_records(db=db) == {}


async def test_discard_that_waits_for_the_start_of_an_apply_deletes_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)

    async with db.start_session() as holding_db, db.start_session() as waiting_db:
        async with holding_db.start_transaction() as starting_db:
            await start_apply_of_staged_schema_change(
                db=starting_db, branch=BRANCH_NAME, schema_change_id=staged.schema_change_id
            )
            started = await read_schema_change_records(db=starting_db)
            waiting = asyncio.create_task(
                build_schema_change_repository(db=waiting_db).discard_staged_schema_change(
                    branch=BRANCH_NAME, schema_change_id=staged.schema_change_id
                )
            )
            await wait_for_a_blocked_transaction(db=db)
        discarded = await asyncio.wait_for(waiting, timeout=WAITING_WRITE_DEADLINE_SECONDS)

    assert discarded is False
    assert await read_schema_change_records(db=db) == started


async def test_recalculation_that_waits_for_the_start_of_an_apply_writes_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)

    async with db.start_session() as holding_db, db.start_session() as waiting_db:
        async with holding_db.start_transaction() as starting_db:
            await start_apply_of_staged_schema_change(
                db=starting_db, branch=BRANCH_NAME, schema_change_id=staged.schema_change_id
            )
            started = await read_schema_change_records(db=starting_db)
            waiting = asyncio.create_task(
                build_schema_change_impact_repository(db=waiting_db).replace_staged_impact_for_recalculation(
                    branch=BRANCH_NAME,
                    schema_change_id=staged.schema_change_id,
                    at=Timestamp(),
                    user_id=STAGING_USER_ID,
                )
            )
            await wait_for_a_blocked_transaction(db=db)
        impact_id = await asyncio.wait_for(waiting, timeout=WAITING_WRITE_DEADLINE_SECONDS)

    assert impact_id is None
    assert await read_schema_change_records(db=db) == started


async def test_stopped_apply_failure_that_waits_for_the_apply_to_be_applied_writes_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)
    started = await start_apply_of_staged_schema_change(
        db=db, branch=BRANCH_NAME, schema_change_id=staged.schema_change_id
    )

    async with db.start_session() as holding_db, db.start_session() as waiting_db:
        async with holding_db.start_transaction() as applying_db:
            applied = await build_schema_change_repository(db=applying_db).mark_staged_applied(
                application_id=started.application_id,
                version=1,
                parent_id=None,
                applied_at=Timestamp(),
                user_id=SYSTEM_USER_ID,
            )
            applied_records = await read_schema_change_records(db=applying_db)
            waiting = asyncio.create_task(
                build_schema_change_repository(db=waiting_db).mark_stopped_apply_failed(
                    application_id=started.application_id, error=STOPPED_APPLY_ERROR, user_id=STAGING_USER_ID
                )
            )
            await wait_for_a_blocked_transaction(db=db)
        failed = await asyncio.wait_for(waiting, timeout=WAITING_WRITE_DEADLINE_SECONDS)

    assert (applied, failed) == (True, False)
    assert await read_schema_change_records(db=db) == applied_records


@dataclass(frozen=True)
class WriteBehindAStartCase:
    name: str
    write: Callable[[SchemaChangeRepository, StagedSchemaChange], Awaitable[object]]
    """The write on the staged change that waits behind the start of an apply of it; it returns none when refused."""


WRITE_BEHIND_A_START_CASES: list[WriteBehindAStartCase] = [
    WriteBehindAStartCase(
        name="staging",
        write=lambda repository, _staged: repository.stage_schema_change(
            branch=BRANCH_NAME,
            operations=build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS),
            at=Timestamp(),
            user_id=STAGING_USER_ID,
        ),
    ),
    WriteBehindAStartCase(
        name="second_start",
        write=lambda repository, staged: repository.start_staged_apply(
            schema_change_id=staged.schema_change_id,
            branch=BRANCH_NAME,
            at=Timestamp(),
            branch_schema_changed_at=None,
            user_id=STAGING_USER_ID,
        ),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in WRITE_BEHIND_A_START_CASES])
async def test_write_that_waits_for_the_start_of_an_apply_writes_nothing(
    db: InfrahubDatabase, empty_database: None, case: WriteBehindAStartCase
) -> None:
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)

    async with db.start_session() as holding_db, db.start_session() as waiting_db:
        async with holding_db.start_transaction() as starting_db:
            await start_apply_of_staged_schema_change(
                db=starting_db, branch=BRANCH_NAME, schema_change_id=staged.schema_change_id
            )
            started = await read_schema_change_records(db=starting_db)
            waiting = asyncio.create_task(case.write(build_schema_change_repository(db=waiting_db), staged))
            await wait_for_a_blocked_transaction(db=db)
        written = await asyncio.wait_for(waiting, timeout=WAITING_WRITE_DEADLINE_SECONDS)

    assert written is None
    assert await read_schema_change_records(db=db) == started
