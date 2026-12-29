from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import SYSTEM_USER_ID, SchemaOperationCause, SchemaPathType
from infrahub.core.models import SchemaItemCause, SchemaUpdateMigrationInfo
from infrahub.core.path import SchemaPath
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_STEPS_MAX_LIMIT,
)
from infrahub.core.schema_change.enums import (
    SchemaChangeEdgeType,
    SchemaChangeMigrationStatus,
    SchemaChangeRecordLabel,
    SchemaChangeSource,
    SchemaChangeStatus,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import build_schema_change_history_reader, build_schema_change_repository
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.staging.staged_schema_cache import (
    StagedSchemaEntry,
)
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub_sdk import InfrahubClient

    from infrahub.core.schema_change.models import (
        SchemaChange,
        SchemaChangeApplication,
        SchemaChangeMigration,
        SchemaChangeStep,
    )
    from infrahub.core.schema_change.repository import SchemaChangeRepository, StagedSchemaChange
    from infrahub.database import InfrahubDatabase

SEEDED_OPERATION_KIND = "TestCar"
SEEDED_OPERATION_ELEMENT = "color"
SEEDED_OPERATION_PROPERTY = "label"
SEEDED_FAILURE_ERROR = "The migration node.attribute.add failed on 2 nodes"
SEEDED_SUMMARY = "testcar_color_update"
"""The summary of a seeded schema change with one operation; `_and_<n>_more` follows when it has more."""

SCHEMA_CHANGE_RECORD_LABEL_EXPRESSION = "|".join(label.value for label in SchemaChangeRecordLabel)
STAGING_ACCOUNT_ID = "9d1f4f0e-0f8c-4a0f-8a3c-2b1f6f0e7d55"
"""The account that stages the seeded schema changes."""
SEEDED_NBR_STAGED_OPERATIONS = 2


def seeded_operation_value(position: int) -> str:
    return f"Color {position}"


def build_seeded_operations(nbr_operations: int) -> list[SchemaOperation]:
    """Return operations that each change the label of one attribute, told apart by their value."""
    return [
        SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_PROPERTY,
            kind=SEEDED_OPERATION_KIND,
            section=SchemaOperationSection.ATTRIBUTES,
            element_name=SEEDED_OPERATION_ELEMENT,
            property_name=SEEDED_OPERATION_PROPERTY,
            value=seeded_operation_value(position),
            previous_value=seeded_operation_value(position - 1),
        )
        for position in range(nbr_operations)
    ]


async def stage_seeded_change(
    *,
    db: InfrahubDatabase,
    branch_name: str,
    nbr_operations: int = SEEDED_NBR_STAGED_OPERATIONS,
    user_id: str = STAGING_ACCOUNT_ID,
) -> StagedSchemaChange:
    """Stage a schema change of seeded operations on a branch, with a running impact, in place of the one it holds."""
    staged = await build_schema_change_repository(db=db).stage_schema_change(
        branch=branch_name,
        operations=build_seeded_operations(nbr_operations=nbr_operations),
        at=Timestamp(),
        user_id=user_id,
    )
    assert staged is not None, f"The staging on the branch {branch_name} wrote nothing"
    return staged


async def read_staged_id(*, db: InfrahubDatabase, branch_name: str) -> str | None:
    """Return the ID of the schema change staged on a branch, or none when it stages none."""
    staged = await build_schema_change_repository(db=db).get_staged_schema_change(branch=branch_name)
    return None if staged is None else str(staged.schema_change.uuid)


def stated_cause(*, position: int) -> SchemaItemCause:
    return SchemaItemCause(operation_position=position, cause=SchemaOperationCause.STATED)


def derived_cause(*, position: int) -> SchemaItemCause:
    return SchemaItemCause(operation_position=position, cause=SchemaOperationCause.DERIVED)


def attribute_migration(
    *,
    migration_name: str = "node.attribute.add",
    kind: str = "TestCar",
    field_name: str = "color",
    causes: Sequence[SchemaItemCause] = (),
) -> SchemaUpdateMigrationInfo:
    return SchemaUpdateMigrationInfo(
        migration_name=migration_name,
        path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=kind, field_name=field_name),
        causes=list(causes),
    )


@dataclass(frozen=True)
class MigrationSeed:
    """One migration of the step of a load, and the status its record ends with."""

    migration: SchemaUpdateMigrationInfo
    status: SchemaChangeMigrationStatus = SchemaChangeMigrationStatus.WAITING
    nbr_migrations_executed: int | None = None
    errors: tuple[str, ...] = ()


@dataclass(frozen=True)
class BranchHistorySeed:
    """The schema changes to create on one branch, in the order they are created."""

    branch: str
    changes: Sequence[SchemaChangeStatus]
    """`applied`, `failed` or `running`, one item for each schema change."""

    nbr_operations: int = 1
    migrations: Sequence[MigrationSeed] = ()
    """The migrations of the step of the load of each schema change of the branch."""

    first_version: int = 1
    """The version of the first applied schema change; the next applied ones follow it."""

    first_parent_id: str | None = None
    """The parent of the first applied schema change, such as one of main for a branch."""


@dataclass(frozen=True)
class SeededSchemaChange:
    id: str
    application_id: str
    branch: str
    status: SchemaChangeStatus
    version: int | None
    parent_id: str | None
    at: Timestamp
    """The timestamp of the application, which is also `applied_at` for an applied schema change."""

    operations: list[SchemaOperation]


@dataclass(frozen=True)
class SeededSchemaChangeHistory:
    schema_changes: list[SeededSchemaChange] = field(default_factory=list)
    """In the order they were created."""

    def on_branch(self, branch: str) -> list[SeededSchemaChange]:
        return [change for change in self.schema_changes if change.branch == branch]

    def applied_on_branch(self, branch: str) -> list[SeededSchemaChange]:
        return [change for change in self.on_branch(branch) if change.status == SchemaChangeStatus.APPLIED]


async def seed_schema_change_history(
    *, db: InfrahubDatabase, branches: Sequence[BranchHistorySeed], user_id: str = SYSTEM_USER_ID
) -> SeededSchemaChangeHistory:
    """Create schema changes, their applications, each with one step, and their migration records through the repository.

    The branches are seeded in the order given. An applied schema change gets the next version of
    its branch and the applied schema change before it as its parent. A failed schema change gets
    `SEEDED_FAILURE_ERROR`, after its migration records got their statuses, so a record seeded as
    `applied` becomes `rolled_back`.

    Raises:
        ValueError: When a branch seed asks for a status that a load does not leave.

    """
    repository = build_schema_change_repository(db=db)
    seeded: list[SeededSchemaChange] = []

    for branch_seed in branches:
        next_version = branch_seed.first_version
        parent_id = branch_seed.first_parent_id
        for status in branch_seed.changes:
            operations = build_seeded_operations(nbr_operations=branch_seed.nbr_operations)
            at = Timestamp()
            created = await repository.create_schema_change(
                branch=branch_seed.branch, operations=operations, at=at, user_id=user_id, source=SchemaChangeSource.USER
            )
            await _seed_migrations(repository=repository, step_id=created.step_id, migrations=branch_seed.migrations)

            version: int | None = None
            change_parent_id: str | None = None
            match status:
                case SchemaChangeStatus.APPLIED:
                    version = next_version
                    change_parent_id = parent_id
                    await repository.mark_applied(
                        schema_change_id=created.schema_change_id,
                        step_id=created.step_id,
                        version=version,
                        parent_id=change_parent_id,
                        applied_at=at,
                        user_id=user_id,
                    )
                    next_version += 1
                    parent_id = created.schema_change_id
                case SchemaChangeStatus.FAILED:
                    await repository.mark_failed(
                        schema_change_id=created.schema_change_id,
                        step_id=created.step_id,
                        error=SEEDED_FAILURE_ERROR,
                        user_id=user_id,
                    )
                case SchemaChangeStatus.RUNNING:
                    pass
                case SchemaChangeStatus.STAGED:
                    raise ValueError(f"A schema change cannot be seeded with the status {status.value}")

            seeded.append(
                SeededSchemaChange(
                    id=created.schema_change_id,
                    application_id=created.application_id,
                    branch=branch_seed.branch,
                    status=status,
                    version=version,
                    parent_id=change_parent_id,
                    at=at,
                    operations=operations,
                )
            )

    return SeededSchemaChangeHistory(schema_changes=seeded)


async def _seed_migrations(
    *, repository: SchemaChangeRepository, step_id: str, migrations: Sequence[MigrationSeed]
) -> None:
    if not migrations:
        return

    await repository.create_migration_records(step_id=step_id, migrations=[seed.migration for seed in migrations])
    for position, seed in enumerate(migrations):
        if seed.status == SchemaChangeMigrationStatus.WAITING:
            continue
        await repository.set_migration_records_status(
            step_id=step_id,
            positions=[position],
            status=seed.status,
            nbr_migrations_executed=seed.nbr_migrations_executed,
            errors=list(seed.errors),
        )


@dataclass(frozen=True)
class ApplicationWithMigrations:
    application: SchemaChangeApplication
    steps: list[SchemaChangeStep]
    """In the order of their position."""

    migrations: list[SchemaChangeMigration]
    """The migration records of every step of the application, in the order of the steps."""


async def read_applications_with_migrations(
    *, db: InfrahubDatabase, schema_change_ids: Sequence[str]
) -> dict[str, list[ApplicationWithMigrations]]:
    """Return every application of each schema change with its steps and their migration records, read in the largest pages."""
    reader = build_schema_change_history_reader(db=db)
    own_step_pages = await reader.list_schema_change_steps(
        schema_change_ids=schema_change_ids, limit=SCHEMA_CHANGE_STEPS_MAX_LIMIT, offset=0
    )
    applications = {
        schema_change_id: list({entry.application.uuid: entry.application for entry in page.steps}.values())
        for schema_change_id, page in own_step_pages.items()
    }
    application_ids = sorted({application.uuid for listed in applications.values() for application in listed})
    step_pages = await reader.list_steps(parent_ids=application_ids, limit=SCHEMA_CHANGE_STEPS_MAX_LIMIT, offset=0)
    step_ids = [step.uuid for page in step_pages.values() for step in page.steps]
    migration_pages = await reader.list_migrations(
        step_ids=step_ids, limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT, offset=0
    )
    return {
        schema_change_id: [
            ApplicationWithMigrations(
                application=application,
                steps=step_pages[application.uuid].steps,
                migrations=[
                    caused.migration
                    for step in step_pages[application.uuid].steps
                    for caused in migration_pages[step.uuid].migrations
                ],
            )
            for application in listed
        ]
        for schema_change_id, listed in applications.items()
    }


async def load_schema_and_read_schema_change(
    *, client: InfrahubClient, db: InfrahubDatabase, schemas: list[dict[str, Any]], branch: str
) -> SchemaChange:
    """Load schema files on a branch through the API client and return the schema change that the load stored.

    A load whose migration fails stores a schema change with the status `failed`, which is returned like any other.

    Raises:
        AssertionError: When the load did not store exactly one schema change, as when it changes nothing in the schema.

    """
    reader = build_schema_change_history_reader(db=db)
    nbr_before = await reader.count_schema_changes(branch=branch)

    response = await client.schema.load(schemas=schemas, branch=branch)

    newest = await reader.list_schema_changes(branch=branch, limit=1, offset=0)
    nbr_stored = newest.count - nbr_before
    assert nbr_stored == 1, (
        f"The load stored {nbr_stored} schema changes on the branch {branch}; the server returned {response.errors}"
    )
    [entry] = newest.entries
    return entry.schema_change


@dataclass(frozen=True)
class StoredSchemaChangeRecord:
    """One record vertex as the database holds it."""

    labels: tuple[str, ...]
    properties: dict[str, object]
    edges: tuple[tuple[str, str, str], ...]
    """Each edge that leaves the record, as its type, the `uuid` of its end and its `cause`, sorted.

    The cause is an empty text for an edge that has none.
    """

    @property
    def label(self) -> str:
        (label,) = self.labels
        return label

    @property
    def links(self) -> tuple[tuple[str, str], ...]:
        """Each migration record that an operation caused, as its `uuid` and the cause, sorted; empty for other records."""
        return tuple(self.causes(SchemaChangeEdgeType.SCHEMA_OPERATION_CAUSED_MIGRATION.value))

    def peers(self, edge_type: str) -> list[str]:
        return [peer_id for stored_type, peer_id, _ in self.edges if stored_type == edge_type]

    def causes(self, edge_type: str) -> list[tuple[str, str]]:
        """Return each record that this operation caused through the edge type, as its `uuid` and the cause."""
        return [(peer_id, cause) for stored_type, peer_id, cause in self.edges if stored_type == edge_type]


RETURN_STORED_RECORD = """
        RETURN record.uuid AS uuid, labels(record) AS labels, properties(record) AS properties,
            [(record)-[edge]->(peer) | [type(edge), peer.uuid, coalesce(edge.cause, "")]] AS edges
"""


def _stored_records(results: Sequence[Any]) -> dict[str, StoredSchemaChangeRecord]:
    records = {
        str(result.get("uuid")): StoredSchemaChangeRecord(
            labels=tuple(sorted(str(label) for label in result.get("labels"))),
            properties=dict(result.get("properties")),
            edges=tuple(
                sorted((str(edge_type), str(peer_id), str(cause)) for edge_type, peer_id, cause in result.get("edges"))
            ),
        )
        for result in results
    }
    assert len(records) == len(results), "Two schema change records share a UUID"
    return records


async def read_schema_change_records(*, db: InfrahubDatabase) -> dict[str, StoredSchemaChangeRecord]:
    """Return every schema change record of every branch, by UUID."""
    results = await db.execute_query(
        query=f"""
        MATCH (record:{SCHEMA_CHANGE_RECORD_LABEL_EXPRESSION})
        {RETURN_STORED_RECORD}
        """,
        name="test_schema_change_records",
    )
    return _stored_records(results)


async def read_branch_schema_change_records(
    *, db: InfrahubDatabase, branch: str
) -> dict[str, StoredSchemaChangeRecord]:
    """Return the schema changes of a branch and every operation, step, application and migration record under them, by UUID.

    An application is under a schema change when it holds a step of it.
    """
    results = await db.execute_query(
        query=f"""
        MATCH (schema_change:{SchemaChangeRecordLabel.SCHEMA_CHANGE.value} {{branch: $branch}})
        OPTIONAL MATCH (schema_change)-[:{SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value}]->(operation)
        OPTIONAL MATCH (schema_change)-[:{SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_STEP.value}]->(step)
        OPTIONAL MATCH (application)-[:{SchemaChangeEdgeType.SCHEMA_APPLICATION_HAS_STEP.value}]->(step)
        OPTIONAL MATCH (step)-[:{SchemaChangeEdgeType.SCHEMA_STEP_HAS_MIGRATION.value}]->(migration)
        UNWIND [schema_change, operation, step, application, migration] AS record
        WITH DISTINCT record
        WHERE record IS NOT NULL
        {RETURN_STORED_RECORD}
        """,
        params={"branch": branch},
        name="test_schema_change_records_of_branch",
    )
    return _stored_records(results)


async def count_schema_operation_migration_links(*, db: InfrahubDatabase) -> int:
    """Count the edges from an operation to a migration record that it caused, on every branch."""
    results = await db.execute_query(
        query=f"""
        MATCH ()-[link:{SchemaChangeEdgeType.SCHEMA_OPERATION_CAUSED_MIGRATION.value}]->()
        RETURN count(link) AS nbr_links
        """,
        name="test_count_schema_operation_migration_links",
    )
    return int(results[0].get("nbr_links"))


async def count_schema_change_records(*, db: InfrahubDatabase, uuids: Sequence[str] | None = None) -> int:
    """Count the record vertices of every branch, or only those with one of the UUIDs given."""
    results = await db.execute_query(
        query=f"""
        MATCH (record:{SCHEMA_CHANGE_RECORD_LABEL_EXPRESSION})
        WHERE $uuids IS NULL OR record.uuid IN $uuids
        RETURN count(record) AS nbr_records
        """,
        params={"uuids": list(uuids) if uuids is not None else None},
        name="test_count_schema_change_records",
    )
    return int(results[0].get("nbr_records"))


async def count_schema_change_record_edges_to_root(*, db: InfrahubDatabase) -> int:
    """Count the edges between a record vertex and the root vertex, in either direction."""
    results = await db.execute_query(
        query=f"""
        MATCH (record:{SCHEMA_CHANGE_RECORD_LABEL_EXPRESSION})-[edge]-(:Root)
        RETURN count(edge) AS nbr_edges
        """,
        name="test_count_schema_change_record_edges_to_root",
    )
    return int(results[0].get("nbr_edges"))


def refusal_blocks_with_sorted_messages(refusal: str) -> list[tuple[str, list[str]]]:
    """Return the line and the sorted messages of each block of a schema refusal.

    The messages are sorted because the nodes that share a refused value come back from the database in no order.
    """
    blocks: list[tuple[str, list[str]]] = []
    for line in refusal.split("\n"):
        if " failed. " in line:
            blocks.append((line, []))
        else:
            assert blocks, f"The refusal does not start with the line of a failed validation:\n{refusal}"
            blocks[-1][1].append(line)
    return [(line, sorted("\n".join(message_lines).split(",\n"))) for line, message_lines in blocks]


def build_staged_schema_entry(branch_name: str) -> StagedSchemaEntry:
    """Return a cache entry of the staged schema of the branch, built from fixed hashes and an empty schema."""
    return StagedSchemaEntry(
        schema_hash="hash-1",
        default_branch_schema_hash="default-hash-1",
        schema_change_id="change-1",
        schema=SchemaBranch(cache={}, name=branch_name),
    )
