from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub_sdk.uuidt import UUIDT

from infrahub.api.schema import build_candidate_from_submitted_schemas
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.update_coordinator import DirectMigrations, SchemaUpdateCoordinator
from infrahub.core.schema_change.enums import SchemaChangeSource
from infrahub.core.schema_change.factory import build_schema_candidate_builder, build_schema_change_application_runner
from infrahub.core.timestamp import Timestamp
from tests.helpers.schema_change import SEEDED_SUMMARY

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

SEEDED_RESOLUTIONS_HASH = "d41d8cd98f00b204e9800998ecf8427e"
SEEDED_FAILING_NODE_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
SEEDED_FAILING_NODE_DETAIL = "The attribute color has no value"


@dataclass(frozen=True)
class MigrationRecordSeed:
    field_name: str
    status: str = "waiting"
    errors: tuple[str, ...] = ()
    causes: tuple[tuple[int, str], ...] = ()
    """Each cause, as the position of an operation of the schema change of the step and `stated` or `derived`."""


@dataclass(frozen=True)
class ValidationRecordSeed:
    field_name: str
    result: str = "passed"
    """`passed`, `error`, or `failed`, which stores one failing node."""

    causes: tuple[tuple[int, str], ...] = ()
    """Each cause, as the position of an operation of the schema change of the step and `stated` or `derived`."""

    failing_nodes: tuple[tuple[str, str], ...] | None = None
    """The ID and the detail of each stored failing node of a `failed` record; one seeded node when not given."""

    failing_nodes_total: int | None = None
    """The total of failing nodes of a `failed` record; the number of stored nodes when not given."""


@dataclass(frozen=True)
class StepSeed:
    direction: str
    status: str
    schema_change_id: str | None
    """The schema change that the step is linked to; none for a step whose schema change was deleted."""

    source_schema_change_id: str | None = None
    """The schema change whose operations the step read; the linked schema change when not given."""

    position: int | None = None
    """The position inside the parent; the index of the seed when not given."""

    at: Timestamp | None = None
    summary: str = SEEDED_SUMMARY
    left_out_operations: str = "[]"
    error: str | None = None
    migrations: Sequence[MigrationRecordSeed] = ()
    validations: Sequence[ValidationRecordSeed] = ()


@dataclass(frozen=True)
class SeededStep:
    id: str
    position: int
    migration_ids: list[str]
    """In the order of the position of the migration records."""

    validation_ids: list[str]
    """In the order of the position of the validation records."""


@dataclass(frozen=True)
class SeededStepParent:
    """A seeded application or impact, with the records under it."""

    id: str
    steps: list[SeededStep]
    """In the order of the seeds."""

    final_validation_ids: list[str]
    """The validation records that hang from an application directly; empty for an impact."""

    @property
    def record_ids(self) -> set[str]:
        """The parent and every step, migration record and validation record under it."""
        ids = {self.id, *self.final_validation_ids}
        for step in self.steps:
            ids.update([step.id, *step.migration_ids, *step.validation_ids])
        return ids


@dataclass(frozen=True)
class StoredRecord:
    """One record vertex as the database holds it."""

    label: str
    properties: dict[str, object]
    edges: tuple[tuple[str, str, str], ...]
    """Each edge that leaves the record, as its type, the `uuid` of its end and its `cause`, sorted.

    The cause is an empty text for an edge that has none.
    """

    def peers(self, edge_type: str) -> list[str]:
        return [peer_id for stored_type, peer_id, _ in self.edges if stored_type == edge_type]

    def causes(self, edge_type: str) -> list[tuple[str, str]]:
        """Return each record that this operation caused through the edge type, as its `uuid` and the cause."""
        return [(peer_id, cause) for stored_type, peer_id, cause in self.edges if stored_type == edge_type]


async def read_schema_change_records(*, db: InfrahubDatabase) -> dict[str, StoredRecord]:
    """Return every schema change record of every branch, by UUID."""
    results = await db.execute_query(
        query="""
        MATCH (record:SchemaChange|SchemaChangeOperation|SchemaChangeApplication|SchemaChangeStep
            |SchemaChangeMigration|SchemaChangeValidation|SchemaChangeImpact)
        RETURN record.uuid AS uuid, labels(record) AS labels, properties(record) AS properties,
            [(record)-[edge]->(peer) | [type(edge), peer.uuid, coalesce(edge.cause, "")]] AS edges
        """,
        name="test_schema_change_records",
    )
    records: dict[str, StoredRecord] = {}
    for result in results:
        (label,) = result.get("labels")
        records[str(result.get("uuid"))] = StoredRecord(
            label=str(label),
            properties=dict(result.get("properties")),
            edges=tuple(
                sorted((str(edge_type), str(peer_id), str(cause)) for edge_type, peer_id, cause in result.get("edges"))
            ),
        )
    assert len(records) == len(results), "Two schema change records share a UUID"
    return records


async def read_load_step_id(*, db: InfrahubDatabase, application_id: str) -> str:
    """Return the ID of the one step of the application of a load."""
    results = await db.execute_query(
        query="""
        MATCH (:SchemaChangeApplication {uuid: $application_id})-[:SCHEMA_APPLICATION_HAS_STEP]->(step:SchemaChangeStep)
        RETURN step.uuid AS step_id
        """,
        params={"application_id": application_id},
        name="test_schema_change_load_step",
    )
    step_ids = [str(result.get("step_id")) for result in results]
    assert len(step_ids) == 1, f"The application {application_id} has {len(step_ids)} steps"
    return step_ids[0]


async def seed_application_with_steps(
    *,
    db: InfrahubDatabase,
    branch: str,
    application_type: str,
    status: str,
    at: Timestamp,
    steps: Sequence[StepSeed],
    source_branch: str | None = None,
    branched_from: Timestamp | None = None,
    error: str | None = None,
    final_validations: Sequence[ValidationRecordSeed] = (),
    uuid: str | None = None,
) -> SeededStepParent:
    """Create an application with its steps and their records, as the stored values of each field.

    Args:
        final_validations: The validation records that hang from the application directly.
        uuid: The ID of the application; a new one when not given.

    """
    created_at = Timestamp().to_string()
    application_id = uuid if uuid is not None else str(UUIDT())
    properties: dict[str, str] = {
        "uuid": application_id,
        "branch": branch,
        "application_type": application_type,
        "status": status,
        "at": at.to_string(),
        "created_at": created_at,
        "created_by": SYSTEM_USER_ID,
        "updated_at": created_at,
        "updated_by": SYSTEM_USER_ID,
    }
    if source_branch is not None:
        properties["source_branch"] = source_branch
    if branched_from is not None:
        properties["branched_from"] = branched_from.to_string()
    if error is not None:
        properties["error"] = error
    await db.execute_query(
        query="CREATE (:SchemaChangeApplication $application)",
        params={"application": properties},
        name="test_seed_schema_change_application_with_steps",
    )

    seeded_steps = await _seed_steps(db=db, steps=steps, created_at=created_at)
    await db.execute_query(
        query="""
        MATCH (application:SchemaChangeApplication {uuid: $application_id})
        UNWIND $step_ids AS step_id
        MATCH (step:SchemaChangeStep {uuid: step_id})
        CREATE (application)-[:SCHEMA_APPLICATION_HAS_STEP]->(step)
        """,
        params={"application_id": application_id, "step_ids": [step.id for step in seeded_steps]},
        name="test_seed_schema_change_application_steps",
    )

    final_validation_records = [
        _validation_properties(seed=seed, position=position, created_at=created_at)
        for position, seed in enumerate(final_validations)
    ]
    await db.execute_query(
        query="""
        MATCH (application:SchemaChangeApplication {uuid: $application_id})
        UNWIND $validations AS seeded
        CREATE (application)-[:SCHEMA_APPLICATION_HAS_VALIDATION]->(validation:SchemaChangeValidation)
        SET validation = seeded
        """,
        params={"application_id": application_id, "validations": final_validation_records},
        name="test_seed_schema_change_final_validations",
    )
    return SeededStepParent(
        id=application_id,
        steps=seeded_steps,
        final_validation_ids=[str(record["uuid"]) for record in final_validation_records],
    )


async def seed_impact_with_steps(
    *,
    db: InfrahubDatabase,
    branch: str,
    steps: Sequence[StepSeed],
    calculated_at: Timestamp,
    branched_from: Timestamp,
    impact_type: str = "before_merge",
    refusals: Sequence[str] = (),
) -> SeededStepParent:
    """Create an impact with its steps and their records, as the stored values of each field."""
    created_at = Timestamp().to_string()
    impact_id = str(UUIDT())
    await db.execute_query(
        query="CREATE (:SchemaChangeImpact $impact)",
        params={
            "impact": {
                "uuid": impact_id,
                "impact_type": impact_type,
                "branch": branch,
                "calculated_at": calculated_at.to_string(),
                "calculated_by": SYSTEM_USER_ID,
                "branched_from": branched_from.to_string(),
                "resolutions_hash": SEEDED_RESOLUTIONS_HASH,
                "refusals": list(refusals),
            }
        },
        name="test_seed_schema_change_impact",
    )

    seeded_steps = await _seed_steps(db=db, steps=steps, created_at=created_at)
    await db.execute_query(
        query="""
        MATCH (impact:SchemaChangeImpact {uuid: $impact_id})
        UNWIND $step_ids AS step_id
        MATCH (step:SchemaChangeStep {uuid: step_id})
        CREATE (impact)-[:SCHEMA_IMPACT_HAS_STEP]->(step)
        """,
        params={"impact_id": impact_id, "step_ids": [step.id for step in seeded_steps]},
        name="test_seed_schema_change_impact_steps",
    )
    return SeededStepParent(id=impact_id, steps=seeded_steps, final_validation_ids=[])


async def _seed_steps(*, db: InfrahubDatabase, steps: Sequence[StepSeed], created_at: str) -> list[SeededStep]:
    """Create the steps, their link to a schema change and their records; the caller links them to their parent.

    Raises:
        ValueError: When a step seed names neither the schema change it is linked to nor the one it read.

    """
    step_records: list[dict[str, str | int]] = []
    schema_change_links: list[dict[str, str]] = []
    migrations: list[dict[str, object]] = []
    validations: list[dict[str, object]] = []
    migration_causes: list[dict[str, str | int]] = []
    validation_causes: list[dict[str, str | int]] = []
    seeded_steps: list[SeededStep] = []

    for index, seed in enumerate(steps):
        source_schema_change_id = seed.source_schema_change_id or seed.schema_change_id
        if source_schema_change_id is None:
            raise ValueError("A step seed needs the schema change it is linked to or the one it read")
        step_id = str(UUIDT())
        position = seed.position if seed.position is not None else index
        step: dict[str, str | int] = {
            "uuid": step_id,
            "position": position,
            "direction": seed.direction,
            "status": seed.status,
            "summary": seed.summary,
            "source_schema_change_id": source_schema_change_id,
            "left_out_operations": seed.left_out_operations,
            "created_at": created_at,
            "updated_at": created_at,
        }
        if seed.at is not None:
            step["at"] = seed.at.to_string()
        if seed.error is not None:
            step["error"] = seed.error
        step_records.append(step)
        if seed.schema_change_id is not None:
            schema_change_links.append({"step_id": step_id, "schema_change_id": seed.schema_change_id})

        migration_ids: list[str] = []
        for migration_position, migration_seed in enumerate(seed.migrations):
            migration_id = str(UUIDT())
            migration_ids.append(migration_id)
            migrations.append(
                {
                    "step_id": step_id,
                    "properties": {
                        "uuid": migration_id,
                        "position": migration_position,
                        "migration_name": "node.attribute.add",
                        "path_type": "attribute",
                        "schema_kind": "TestCar",
                        "field_name": migration_seed.field_name,
                        "status": migration_seed.status,
                        "errors": list(migration_seed.errors),
                        "created_at": created_at,
                        "updated_at": created_at,
                    },
                }
            )
            migration_causes.extend(
                _cause_rows(seed=seed, record_id=migration_id, causes=migration_seed.causes, record="migration")
            )

        validation_ids: list[str] = []
        for validation_position, validation_seed in enumerate(seed.validations):
            validation = _validation_properties(
                seed=validation_seed, position=validation_position, created_at=created_at
            )
            validation_id = str(validation["uuid"])
            validation_ids.append(validation_id)
            validations.append({"step_id": step_id, "properties": validation})
            validation_causes.extend(
                _cause_rows(seed=seed, record_id=validation_id, causes=validation_seed.causes, record="validation")
            )

        seeded_steps.append(
            SeededStep(id=step_id, position=position, migration_ids=migration_ids, validation_ids=validation_ids)
        )

    await db.execute_query(
        query="""
        UNWIND $steps AS seeded
        CREATE (step:SchemaChangeStep)
        SET step = seeded
        """,
        params={"steps": step_records},
        name="test_seed_schema_change_steps",
    )
    await _create_counted(
        db=db,
        query="""
        UNWIND $rows AS link
        MATCH (schema_change:SchemaChange {uuid: link.schema_change_id})
        MATCH (step:SchemaChangeStep {uuid: link.step_id})
        CREATE (schema_change)-[:SCHEMA_CHANGE_HAS_STEP]->(step)
        RETURN count(*) AS nbr_created
        """,
        rows=schema_change_links,
        name="test_seed_schema_change_step_links",
    )
    await _create_counted(
        db=db,
        query="""
        UNWIND $rows AS seeded
        MATCH (step:SchemaChangeStep {uuid: seeded.step_id})
        CREATE (step)-[:SCHEMA_STEP_HAS_MIGRATION]->(migration:SchemaChangeMigration)
        SET migration = seeded.properties
        RETURN count(*) AS nbr_created
        """,
        rows=migrations,
        name="test_seed_schema_change_step_migrations",
    )
    await _create_counted(
        db=db,
        query="""
        UNWIND $rows AS seeded
        MATCH (step:SchemaChangeStep {uuid: seeded.step_id})
        CREATE (step)-[:SCHEMA_STEP_HAS_VALIDATION]->(validation:SchemaChangeValidation)
        SET validation = seeded.properties
        RETURN count(*) AS nbr_created
        """,
        rows=validations,
        name="test_seed_schema_change_step_validations",
    )
    await _create_counted(
        db=db,
        query="""
        UNWIND $rows AS seeded
        MATCH (:SchemaChange {uuid: seeded.schema_change_id})-[:SCHEMA_CHANGE_HAS_OPERATION]->
            (operation:SchemaChangeOperation {position: seeded.operation_position})
        MATCH (migration:SchemaChangeMigration {uuid: seeded.record_id})
        CREATE (operation)-[:SCHEMA_OPERATION_CAUSED_MIGRATION {cause: seeded.cause}]->(migration)
        RETURN count(*) AS nbr_created
        """,
        rows=migration_causes,
        name="test_seed_schema_change_migration_causes",
    )
    await _create_counted(
        db=db,
        query="""
        UNWIND $rows AS seeded
        MATCH (:SchemaChange {uuid: seeded.schema_change_id})-[:SCHEMA_CHANGE_HAS_OPERATION]->
            (operation:SchemaChangeOperation {position: seeded.operation_position})
        MATCH (validation:SchemaChangeValidation {uuid: seeded.record_id})
        CREATE (operation)-[:SCHEMA_OPERATION_CAUSED_VALIDATION {cause: seeded.cause}]->(validation)
        RETURN count(*) AS nbr_created
        """,
        rows=validation_causes,
        name="test_seed_schema_change_validation_causes",
    )
    return seeded_steps


async def _create_counted(*, db: InfrahubDatabase, query: str, rows: Sequence[Mapping[str, object]], name: str) -> None:
    """Run a seed statement that creates one record or edge for each row, and fail when a row created nothing."""
    results = await db.execute_query(query=query, params={"rows": list(rows)}, name=name)
    nbr_created = int(results[0].get("nbr_created"))
    assert nbr_created == len(rows), f"The seed {name} created {nbr_created} of {len(rows)} rows"


def _cause_rows(
    *, seed: StepSeed, record_id: str, causes: Sequence[tuple[int, str]], record: str
) -> list[dict[str, str | int]]:
    if causes and seed.schema_change_id is None:
        raise ValueError(f"A {record} record of a step without a schema change cannot have a cause")
    return [
        {
            "record_id": record_id,
            "schema_change_id": str(seed.schema_change_id),
            "operation_position": operation_position,
            "cause": cause,
        }
        for operation_position, cause in causes
    ]


def _validation_properties(*, seed: ValidationRecordSeed, position: int, created_at: str) -> dict[str, object]:
    failing_nodes: tuple[tuple[str, str], ...] = ()
    if seed.result == "failed":
        failing_nodes = (
            seed.failing_nodes
            if seed.failing_nodes is not None
            else ((SEEDED_FAILING_NODE_ID, SEEDED_FAILING_NODE_DETAIL),)
        )
    properties: dict[str, object] = {
        "uuid": str(UUIDT()),
        "position": position,
        "constraint_name": "attribute.optional.update",
        "path_type": "attribute",
        "schema_kind": "TestCar",
        "field_name": seed.field_name,
        "property_name": "optional",
        "result": seed.result,
        "failing_nodes_total": seed.failing_nodes_total if seed.failing_nodes_total is not None else len(failing_nodes),
        "failing_node_ids": [node_id for node_id, _ in failing_nodes],
        "failing_node_details": [detail for _, detail in failing_nodes],
        "created_at": created_at,
    }
    if seed.result == "error":
        properties["error"] = "The validation could not read the nodes"
    return properties


async def set_schema_change_status(*, db: InfrahubDatabase, schema_change_id: str, status: str) -> None:
    """Write a status on a stored schema change directly, for a status that no repository write sets."""
    results = await db.execute_query(
        query="""
        MATCH (schema_change:SchemaChange {uuid: $schema_change_id})
        SET schema_change.status = $status
        RETURN schema_change.uuid AS uuid
        """,
        params={"schema_change_id": schema_change_id, "status": status},
        name="test_schema_change_set_status",
    )
    assert len(results) == 1, f"The schema change {schema_change_id} is not stored"


async def load_schema_file(*, db: InfrahubDatabase, branch: Branch, schema_file: dict[str, Any]) -> None:
    """Load a schema file on a branch in this process as a schema load does: it saves the schema, runs the migrations and stores a schema change."""
    branch_schema = registry.schema.get_schema_branch(name=branch.name)
    submitted = await build_candidate_from_submitted_schemas(
        db=db,
        candidate_builder=build_schema_candidate_builder(),
        branch_schema=branch_schema,
        default_branch_schema=registry.schema.get_schema_branch(name=registry.default_branch),
        schemas=[SchemaRoot(**schema_file)],
    )
    coordinator = SchemaUpdateCoordinator(
        db=db,
        schema_manager=registry.schema,
        rollbacker=GraphRollbacker(db=db),
        migration_runner=SchemaUpdateMigrationRunner(executor=MigrationExecutor.DIRECT),
    )
    runner = build_schema_change_application_runner(
        db=db, executor=coordinator, default_branch_name=registry.default_branch
    )
    await runner.run(
        branch=branch,
        origin_schema=branch_schema.duplicate(),
        candidate=submitted.candidate,
        at=Timestamp(),
        user_id=SYSTEM_USER_ID,
        source=SchemaChangeSource.USER,
        migrations_run=DirectMigrations(),
    )
