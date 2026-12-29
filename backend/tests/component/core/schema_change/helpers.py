from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from infrahub_sdk.uuidt import UUIDT

from infrahub.core.constants import SYSTEM_USER_ID, SchemaPathType
from infrahub.core.migrations.query.selection import MigrationKindCount
from infrahub.core.path import SchemaPath
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.cleared_fields import SchemaFieldClearsReader
from infrahub.core.schema.update_coordinator import DirectMigrations
from infrahub.core.schema_change.enums import (
    SchemaChangeEdgeType,
    SchemaChangeSource,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.factory import (
    build_rebase_application_repository,
    build_schema_candidate_builder,
    build_schema_change_application_runner,
    build_schema_change_impact_repository,
    build_schema_change_repository,
)
from infrahub.core.schema_change.impact.impact_builder import (
    BuiltImpact,
    BuiltImpactStep,
    ImpactCalculationFacts,
    PlannedMigration,
)
from infrahub.core.schema_change.operations import build_schema_change_summary
from infrahub.core.schema_change.protocols import BranchRegistrySchemaReader
from infrahub.core.schema_change.replay.planner import PlannedStep, StoredSchemaChange
from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
from infrahub.core.schema_change.repository import AppliedSchemaChangeRange
from infrahub.core.schema_change.submitted_candidate import build_candidate_from_submitted_schemas
from infrahub.core.timestamp import Timestamp
from tests.helpers.grace_period import pinned_grace_period
from tests.helpers.schema_change import SEEDED_SUMMARY, attribute_migration, derived_cause, stated_cause
from tests.helpers.schema_load import build_direct_coordinator

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.merge_application_repository import CreatedMergeApplication
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.repository import (
        CreatedSchemaChange,
        SchemaChangeRepository,
        StagedSchemaChange,
        StartedApply,
    )
    from infrahub.database import InfrahubDatabase
    from tests.helpers.schema_change import StoredSchemaChangeRecord

SEEDED_RESOLUTIONS_HASH = "d41d8cd98f00b204e9800998ecf8427e"
SEEDED_SCHEMA_HASH = "0f343b0931126a20f133d67c2b018a3b"
NO_RESOLUTION_HASH = "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945"
"""The hash that the impact of a staged schema change stores, which has no conflict resolution."""

STAGING_USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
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


async def store_applied_schema_change(
    *,
    repository: SchemaChangeRepository,
    branch: str,
    operations: Sequence[SchemaOperation],
    version: int,
    parent_id: str | None = None,
) -> CreatedSchemaChange:
    """Store a schema change of the branch with these operations and mark it applied at this version."""
    at = Timestamp()
    created = await repository.create_schema_change(
        branch=branch, operations=operations, at=at, user_id=SYSTEM_USER_ID, source=SchemaChangeSource.USER
    )
    assert await repository.mark_applied(
        schema_change_id=created.schema_change_id,
        step_id=created.step_id,
        version=version,
        parent_id=parent_id,
        applied_at=at,
        user_id=SYSTEM_USER_ID,
    )
    return created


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
        "target_branch": branch,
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


async def store_applied_rebase(
    *,
    db: InfrahubDatabase,
    default_branch: str,
    branch: str,
    branched_from: Timestamp,
    at: Timestamp,
    steps: Sequence[PlannedStep],
) -> CreatedMergeApplication:
    """Store an applied rebase of the branch, with one second between the timestamps of its steps.

    Each step has one migration record and one validation record, both caused by the operation at position 0 of its
    schema change, and one validation record hangs from the application.
    """
    validation = ValidationOutcome(
        constraint_name="attribute.optional.update",
        schema_path=SchemaPath(
            path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="color", property_name="optional"
        ),
        result=SchemaChangeValidationResult.PASSED,
        error=None,
        failing_nodes_total=0,
        failing_node_ids=(),
        failing_node_details=(),
        causes=(stated_cause(position=0),),
    )
    rebases = build_rebase_application_repository(db=db)
    created = await rebases.create_merge_application(
        target_branch=branch,
        source_branch=default_branch,
        branched_from=branched_from,
        at=at,
        steps=steps,
        user_id=SYSTEM_USER_ID,
    )
    await rebases.create_step_validation_records(validations={step_id: [validation] for step_id in created.step_ids})
    await rebases.create_final_validation_records(application_id=created.application_id, validations=[validation])
    for position, step_id in enumerate(created.step_ids, start=1):
        assert await rebases.mark_step_running(step_id=step_id, at=at.add(seconds=position))
        await build_schema_change_repository(db=db).create_migration_records(
            step_id=step_id, migrations=[attribute_migration(causes=[stated_cause(position=0)])]
        )
        assert await rebases.mark_step_applied(step_id=step_id)
    assert await rebases.complete_merge_application(
        application_id=created.application_id,
        default_branch=default_branch,
        copies=[],
        parent_id=None,
        user_id=SYSTEM_USER_ID,
    )
    return created


async def seed_impact_with_steps(
    *,
    db: InfrahubDatabase,
    branch: str,
    steps: Sequence[StepSeed],
    calculated_at: Timestamp,
    branched_from: Timestamp,
    impact_type: str = "before_merge",
    refusals: Sequence[str] = (),
    schema_change_id: str | None = None,
) -> SeededStepParent:
    """Create an impact with its steps and their records, as the stored values of each field.

    With `schema_change_id`, the impact is also linked to that schema change.
    """
    created_at = Timestamp().to_string()
    impact_id = str(UUIDT())
    await db.execute_query(
        query="CREATE (:SchemaChangeImpact $impact)",
        params={
            "impact": {
                "uuid": impact_id,
                "impact_type": impact_type,
                "branch": branch,
                "status": "done",
                "calculated_at": calculated_at.to_string(),
                "calculated_by": SYSTEM_USER_ID,
                "branched_from": branched_from.to_string(),
                "schema_hash": SEEDED_SCHEMA_HASH,
                "resolutions_hash": SEEDED_RESOLUTIONS_HASH,
                "refusals": list(refusals),
                "invalid_operations": "[]",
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
    if schema_change_id is not None:
        await db.execute_query(
            query="""
            MATCH (impact:SchemaChangeImpact {uuid: $impact_id})
            MATCH (schema_change:SchemaChange {uuid: $schema_change_id})
            CREATE (impact)-[:SCHEMA_IMPACT_HAS_SCHEMA_CHANGE]->(schema_change)
            """,
            params={"impact_id": impact_id, "schema_change_id": schema_change_id},
            name="test_seed_schema_change_impact_schema_change",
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
                        "kind_counts": "[]",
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
    clears_reader = SchemaFieldClearsReader()
    file_clears = clears_reader.read_files(payloads=[schema_file])
    submitted = await build_candidate_from_submitted_schemas(
        db=db,
        candidate_builder=build_schema_candidate_builder(),
        branch_schema=branch_schema,
        default_branch_schema=registry.schema.get_schema_branch(name=registry.default_branch),
        schemas=[SchemaRoot(**schema_file)],
        clears=clears_reader.combine(file_clears=file_clears),
        file_clears=file_clears,
    )
    coordinator = build_direct_coordinator(db=db)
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


BUILT_IMPACT_SCHEMA_HASH = "8f2c1d4e6a7b9c0d1e2f3a4b5c6d7e8f"
BUILT_IMPACT_NBR_OPERATIONS = 3
"""How many operations a staged schema change needs for every cause of a built impact to name one of them."""

BUILT_IMPACT_SUMMARY = "testcar_color_update_and_2_more"
"""The summary of a schema change of that many seeded operations."""

NBR_RECORDS_OF_A_COMPLETED_STAGED_CHANGE = 10
"""A staged schema change of that many operations whose impact is completed with a built impact: the schema change,
its three operations, the impact, its step, two migration records and two validation records."""

BUILT_IMPACT_KIND_COUNTS = (
    MigrationKindCount(kind="ProfileTestCar", node_count=3, deleted_count=3),
    MigrationKindCount(kind="TestCar", node_count=12, deleted_count=0),
)


def build_direct_planned_step(*, schema_change_id: str, operations: Sequence[SchemaOperation]) -> PlannedStep:
    """Return the planned step of a staged schema change, without a candidate, which the records do not store."""
    return PlannedStep(
        direction=SchemaChangeStepDirection.DIRECT,
        schema_change=StoredSchemaChange(
            schema_change_id=schema_change_id,
            version=0,
            applied_at=Timestamp(),
            summary=build_schema_change_summary(operations=operations),
            source=SchemaChangeSource.USER,
            operations=tuple(operations),
        ),
        operations=tuple(operations),
        operation_positions=tuple(range(len(operations))),
        left_out=(),
        origin_schema=None,
        candidate=None,
        last_schema=None,
        replaced_constraints=frozenset(),
        refusal=None,
        checked=True,
        saves_schema=True,
    )


def build_planned_step_of_built_change(
    *, direction: SchemaChangeStepDirection, operations: Sequence[SchemaOperation]
) -> PlannedStep:
    """Return the planned step of a schema change that is not stored, built from the difference between two schemas."""
    step = build_direct_planned_step(schema_change_id=str(UUIDT()), operations=operations)
    return replace(
        step,
        direction=direction,
        schema_change=replace(step.schema_change, version=None, source=SchemaChangeSource.UPGRADE),
    )


def build_built_impact(
    *, schema_change_id: str, operations: Sequence[SchemaOperation], failing_node_ids: Sequence[str]
) -> BuiltImpact:
    """Return an impact of one step with two migrations and two validations, the first of which fails for the nodes given.

    The first migration is caused by the operations at the positions 0 and 2 and the second by the one at 1; the
    failed validation is caused by the operation at 0, and the passed one by those at 1 and 2.
    """
    return BuiltImpact(
        steps=(
            BuiltImpactStep(
                step=build_direct_planned_step(schema_change_id=schema_change_id, operations=operations),
                status=SchemaChangeStepStatus.WOULD_FAIL,
                migrations=(
                    PlannedMigration(
                        migration=attribute_migration(causes=[stated_cause(position=0), derived_cause(position=2)]),
                        kind_counts=BUILT_IMPACT_KIND_COUNTS,
                    ),
                    PlannedMigration(
                        migration=attribute_migration(
                            migration_name="attribute.kind.update",
                            field_name="name",
                            causes=[stated_cause(position=1)],
                        ),
                        kind_counts=(),
                    ),
                ),
                validations=(
                    ValidationOutcome(
                        constraint_name="attribute.optional.update",
                        schema_path=SchemaPath(
                            path_type=SchemaPathType.ATTRIBUTE,
                            schema_kind="TestCar",
                            field_name="color",
                            property_name="optional",
                        ),
                        result=SchemaChangeValidationResult.FAILED,
                        error=None,
                        failing_nodes_total=len(failing_node_ids),
                        failing_node_ids=tuple(failing_node_ids),
                        failing_node_details=tuple(f"The node {node_id} has no color" for node_id in failing_node_ids),
                        causes=(stated_cause(position=0),),
                    ),
                    ValidationOutcome(
                        constraint_name="attribute.kind.update",
                        schema_path=SchemaPath(
                            path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="name"
                        ),
                        result=SchemaChangeValidationResult.PASSED,
                        error=None,
                        failing_nodes_total=0,
                        failing_node_ids=(),
                        failing_node_details=(),
                        causes=(derived_cause(position=1), stated_cause(position=2)),
                    ),
                ),
            ),
        ),
    )


async def stage_with_completed_impact(
    *, db: InfrahubDatabase, branch: str, operations: Sequence[SchemaOperation]
) -> StagedSchemaChange:
    """Stage a schema change on a branch and complete its impact with one step, two migration and two validation records."""
    staged = await build_schema_change_repository(db=db).stage_schema_change(
        branch=branch, operations=operations, at=Timestamp(), user_id=SYSTEM_USER_ID
    )
    assert staged is not None, f"The staging on the branch {branch} wrote nothing"
    assert await complete_staged_impact(db=db, staged=staged, operations=operations)
    return staged


async def complete_staged_impact(
    *, db: InfrahubDatabase, staged: StagedSchemaChange, operations: Sequence[SchemaOperation]
) -> bool:
    """Complete the impact of a staged schema change with one step, two migration and two validation records."""
    return await build_schema_change_impact_repository(db=db).complete_impact(
        impact_id=staged.impact_id,
        built=build_built_impact(
            schema_change_id=staged.schema_change_id, operations=operations, failing_node_ids=[SEEDED_FAILING_NODE_ID]
        ),
        facts=ImpactCalculationFacts(
            calculated_at=Timestamp(), branched_from=Timestamp(), schema_hash=BUILT_IMPACT_SCHEMA_HASH
        ),
        invalid_operations=(),
        schema_error=None,
    )


def staged_record_ids(*, records: Mapping[str, StoredSchemaChangeRecord], staged: StagedSchemaChange) -> list[str]:
    """Return the IDs of a staged schema change, its operations, its impact, the steps of the impact and their records."""
    step_ids = records[staged.impact_id].peers(SchemaChangeEdgeType.SCHEMA_IMPACT_HAS_STEP.value)
    record_ids = [
        staged.schema_change_id,
        staged.impact_id,
        *records[staged.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value),
        *step_ids,
    ]
    for step_id in step_ids:
        record_ids.extend(records[step_id].peers(SchemaChangeEdgeType.SCHEMA_STEP_HAS_MIGRATION.value))
        record_ids.extend(records[step_id].peers(SchemaChangeEdgeType.SCHEMA_STEP_HAS_VALIDATION.value))
    return record_ids


NBR_RECORDS_OF_A_REFUSED_APPLY = 2
"""The application and its step."""

NBR_RECORDS_OF_A_FAILED_APPLY = 3
"""The application, its step and one migration record."""

APPLY_REFUSAL_TEXT = "The staged schema change holds an operation that is not valid"
APPLY_FAILURE_ERROR = "The migration node.attribute.add failed on 2 nodes"


async def start_apply_of_staged_schema_change(
    *, db: InfrahubDatabase, branch: str, schema_change_id: str
) -> StartedApply:
    """Start an apply of the staged schema change of a branch, which leaves its application and its step running."""
    started = await build_schema_change_repository(db=db).start_staged_apply(
        schema_change_id=schema_change_id,
        branch=branch,
        at=Timestamp(),
        branch_schema_changed_at=None,
        user_id=SYSTEM_USER_ID,
    )
    assert started is not None, f"No apply of the schema change {schema_change_id} was started on the branch {branch}"
    return started


async def store_refused_apply(*, db: InfrahubDatabase, branch: str, schema_change_id: str) -> StartedApply:
    """Start an apply of the staged schema change of a branch and refuse it."""
    started = await start_apply_of_staged_schema_change(db=db, branch=branch, schema_change_id=schema_change_id)
    assert await build_schema_change_repository(db=db).mark_staged_refused(
        application_id=started.application_id, text=APPLY_REFUSAL_TEXT, user_id=SYSTEM_USER_ID
    )
    return started


async def store_failed_apply(*, db: InfrahubDatabase, branch: str, schema_change_id: str) -> StartedApply:
    """Start an apply of the staged schema change of a branch, give its step one migration record, and fail it."""
    repository = build_schema_change_repository(db=db)
    started = await start_apply_of_staged_schema_change(db=db, branch=branch, schema_change_id=schema_change_id)
    await repository.create_migration_records(
        step_id=started.step_id, migrations=[attribute_migration(causes=[stated_cause(position=0)])]
    )
    assert await repository.mark_staged_failed(
        application_id=started.application_id, error=APPLY_FAILURE_ERROR, user_id=SYSTEM_USER_ID
    )
    return started


def apply_record_ids(*, records: Mapping[str, StoredSchemaChangeRecord], started: StartedApply) -> list[str]:
    """Return the IDs of the application of an apply, its step and the migration records of the step."""
    return [
        started.application_id,
        started.step_id,
        *records[started.step_id].peers(SchemaChangeEdgeType.SCHEMA_STEP_HAS_MIGRATION.value),
    ]


WAITING_WRITE_DEADLINE_SECONDS = 30
"""How long a write that waited for a lock may take to end once the transaction holding the lock ended."""


STOPPED_APPLY_AGE_HOURS = 1
"""How long ago a stopped apply of a test started."""

STOPPED_APPLY_GRACE_PERIOD_SECONDS = 60
"""Shorter than the hour since a stopped apply of a test started."""


@contextmanager
def pinned_apply_grace_period(seconds: int = STOPPED_APPLY_GRACE_PERIOD_SECONDS) -> Generator[None]:
    """Hold the grace period of an apply at `seconds` whatever the environment sets, by default below the hour since a stopped apply started."""
    with pinned_grace_period(seconds=seconds):
        yield


class RegistrySchemaReader(BranchRegistrySchemaReader):
    """Returns the schema of the branch in the registry, for tests that register a schema without storing it."""

    async def refresh_registry(self, *, branch_name: str) -> SchemaBranch:
        return registry.schema.get_schema_branch(name=branch_name)


async def read_applied_schema_changes(db: InfrahubDatabase, branch: Branch) -> tuple[StoredSchemaChange, ...]:
    """Return the applied schema changes of the branch."""
    applied = await build_schema_change_repository(db=db).list_applied_schema_changes(
        ranges=[AppliedSchemaChangeRange(branch=branch.name)]
    )
    return applied[branch.name].schema_changes
