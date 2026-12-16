import asyncio
import logging
from uuid import uuid4

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations import MIGRATION_MAP
from infrahub.core.migrations.schema.models import SchemaApplyMigrationData, SchemaMigrationPathResponseData
from infrahub.core.migrations.schema.node_scope import BranchDiffNodesScope, MigrationNodeScope
from infrahub.core.migrations.schema.runner import SchemaMigrationRunner, SchemaPathMigrator
from infrahub.core.migrations.schema.scheduler import MigrationScheduler
from infrahub.core.models import SchemaUpdateMigrationInfo
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import SchemaChangeStepNotRunningError
from tests.adapters.migration_recorder import (
    MIGRATION_ENDED,
    MIGRATION_STARTED,
    REGISTER,
    EndedStepMigrationRecorder,
    FailingMigrationRecorder,
    MigrationRecorderCall,
    RecordingMigrationRecorder,
)
from tests.unit.core.migrations.schema.helpers import (
    END,
    START,
    FailingMigrator,
    RecordingMigrator,
    RecordingNodeScopeResolver,
    full_schema_branch,
    path_migration,
)

LOG = logging.getLogger(__name__)
ENDED_STEP_ID = "5b0e9c3d-2a71-4f86-9d14-7c3e8a6f1b20"
MAX_CONCURRENT_GROUPS = 5
SCHEDULER = MigrationScheduler(migration_classes=MIGRATION_MAP)

INTERFACE_SERIAL_ADD = path_migration(
    migration_name="node.attribute.add", schema_kind="TestingInterface", field_name="serial"
)
PHYSICAL_SPEED_ADD = path_migration(
    migration_name="node.attribute.add", schema_kind="TestingPhysicalInterface", field_name="speed"
)
CAR_COLOR_ADD = path_migration(migration_name="node.attribute.add", schema_kind="TestingCar", field_name="color")
CAR_PAINT_RENAME = path_migration(
    migration_name="attribute.name.update", schema_kind="TestingCar", field_name="paint", property_name="name"
)
CAR_OWNER_REMOVE = path_migration(
    migration_name="node.relationship.remove",
    schema_kind="TestingCar",
    path_type=SchemaPathType.RELATIONSHIP,
    field_name="owner",
)
CAR_UNIQUE_UPDATE = path_migration(
    migration_name="attribute.unique.update", schema_kind="TestingCar", field_name="name", property_name="unique"
)
CAR_RENAME = path_migration(
    migration_name="node.name.update",
    schema_kind="TestingCar",
    path_type=SchemaPathType.NODE,
    field_name="name",
    property_name="name",
)
PHYSICAL_RENAME = path_migration(
    migration_name="node.name.update",
    schema_kind="TestingPhysicalInterface",
    path_type=SchemaPathType.NODE,
    field_name="name",
    property_name="name",
)


PHYSICAL_DUPLEX_REMOVE = path_migration(
    migration_name="node.attribute.remove", schema_kind="TestingPhysicalInterface", field_name="duplex"
)
PHYSICAL_SPEED_REMOVE = path_migration(
    migration_name="node.attribute.remove", schema_kind="TestingPhysicalInterface", field_name="speed"
)


def _data(
    migrations: list[SchemaUpdateMigrationInfo], node_scope: MigrationNodeScope | None = None
) -> SchemaApplyMigrationData:
    """Return the data of a migration flow, with the migrations in the order that the scheduler gives them, as the flow receives them."""
    ordered = [positioned.migration for positioned in SCHEDULER.order(migrations=migrations)]
    return SchemaApplyMigrationData(
        branch=Branch(name="main", uuid=uuid4()),
        previous_schema=full_schema_branch(),
        new_schema=full_schema_branch(),
        migrations=ordered,
        at=Timestamp(),
        node_scope=node_scope,
    )


def _runner(
    migrator: SchemaPathMigrator,
    recorder: RecordingMigrationRecorder | None = None,
    max_concurrent_groups: int = MAX_CONCURRENT_GROUPS,
    scope_resolver: RecordingNodeScopeResolver | None = None,
) -> SchemaMigrationRunner:
    return SchemaMigrationRunner(
        scheduler=SCHEDULER,
        migrator=migrator,
        recorder=recorder or RecordingMigrationRecorder(),
        scope_resolver=scope_resolver or RecordingNodeScopeResolver(node_ids=[]),
        max_concurrent_groups=max_concurrent_groups,
        log=LOG,
    )


async def test_a_generic_and_an_inheriting_kind_do_not_run_at_the_same_time() -> None:
    migrator = RecordingMigrator(errors_by_field={})

    errors = await _runner(migrator=migrator).run(data=_data(migrations=[PHYSICAL_SPEED_ADD, INTERFACE_SERIAL_ADD]))

    assert errors == []
    assert migrator.events == [
        (START, "TestingInterface", "serial"),
        (END, "TestingInterface", "serial"),
        (START, "TestingPhysicalInterface", "speed"),
        (END, "TestingPhysicalInterface", "speed"),
    ]


async def test_unrelated_groups_run_at_the_same_time() -> None:
    migrator = RecordingMigrator(errors_by_field={})

    await _runner(migrator=migrator).run(data=_data(migrations=[PHYSICAL_SPEED_ADD, CAR_COLOR_ADD]))

    assert migrator.events == [
        (START, "TestingCar", "color"),
        (START, "TestingPhysicalInterface", "speed"),
        (END, "TestingCar", "color"),
        (END, "TestingPhysicalInterface", "speed"),
    ]


async def test_unrelated_groups_respect_the_concurrency_limit() -> None:
    migrator = RecordingMigrator(errors_by_field={})

    await _runner(migrator=migrator, max_concurrent_groups=1).run(
        data=_data(migrations=[PHYSICAL_SPEED_ADD, CAR_COLOR_ADD])
    )

    assert migrator.events == [
        (START, "TestingCar", "color"),
        (END, "TestingCar", "color"),
        (START, "TestingPhysicalInterface", "speed"),
        (END, "TestingPhysicalInterface", "speed"),
    ]


async def test_kind_updates_run_one_at_a_time() -> None:
    migrator = RecordingMigrator(errors_by_field={})

    await _runner(migrator=migrator).run(data=_data(migrations=[PHYSICAL_RENAME, CAR_RENAME]))

    assert migrator.events == [
        (START, "TestingCar", "name"),
        (END, "TestingCar", "name"),
        (START, "TestingPhysicalInterface", "name"),
        (END, "TestingPhysicalInterface", "name"),
    ]


async def test_phases_run_in_order() -> None:
    migrator = RecordingMigrator(errors_by_field={})

    await _runner(migrator=migrator).run(data=_data(migrations=[CAR_COLOR_ADD, CAR_PAINT_RENAME, CAR_OWNER_REMOVE]))

    assert migrator.events == [
        (START, "TestingCar", "owner"),
        (END, "TestingCar", "owner"),
        (START, "TestingCar", "paint"),
        (END, "TestingCar", "paint"),
        (START, "TestingCar", "color"),
        (END, "TestingCar", "color"),
    ]


async def test_each_record_starts_and_ends_around_its_migration() -> None:
    recorder = RecordingMigrationRecorder()

    await _runner(migrator=RecordingMigrator(errors_by_field={}), recorder=recorder).run(
        data=_data(migrations=[PHYSICAL_SPEED_ADD, INTERFACE_SERIAL_ADD])
    )

    assert recorder.calls == [
        MigrationRecorderCall(method=REGISTER, arguments={"migrations": [INTERFACE_SERIAL_ADD, PHYSICAL_SPEED_ADD]}),
        MigrationRecorderCall(method=MIGRATION_STARTED, arguments={"position": 0}),
        MigrationRecorderCall(
            method=MIGRATION_ENDED,
            arguments={
                "position": 0,
                "result": SchemaMigrationPathResponseData(
                    migration_name="node.attribute.add",
                    schema_path=INTERFACE_SERIAL_ADD.path,
                    errors=[],
                    nbr_migrations_executed=1,
                ),
            },
        ),
        MigrationRecorderCall(method=MIGRATION_STARTED, arguments={"position": 1}),
        MigrationRecorderCall(
            method=MIGRATION_ENDED,
            arguments={
                "position": 1,
                "result": SchemaMigrationPathResponseData(
                    migration_name="node.attribute.add",
                    schema_path=PHYSICAL_SPEED_ADD.path,
                    errors=[],
                    nbr_migrations_executed=1,
                ),
            },
        ),
    ]


async def test_an_error_stops_the_rest_of_its_group_and_later_phases() -> None:
    migrator = RecordingMigrator(errors_by_field={"serial": ["boom"]})

    errors = await _runner(migrator=migrator).run(
        data=_data(migrations=[INTERFACE_SERIAL_ADD, PHYSICAL_SPEED_ADD, CAR_UNIQUE_UPDATE])
    )

    assert errors == ["boom"]
    assert migrator.events == [(START, "TestingInterface", "serial"), (END, "TestingInterface", "serial")]


async def test_errors_from_every_group_of_a_phase_are_returned() -> None:
    recorder = RecordingMigrationRecorder()
    migrator = RecordingMigrator(errors_by_field={"color": ["car failed"], "speed": ["interface failed"]})

    errors = await _runner(migrator=migrator, recorder=recorder).run(
        data=_data(migrations=[CAR_COLOR_ADD, PHYSICAL_SPEED_ADD])
    )

    assert sorted(errors) == ["car failed", "interface failed"]
    assert [(call.method, call.arguments.get("position")) for call in recorder.calls] == [
        (REGISTER, None),
        (MIGRATION_STARTED, 0),
        (MIGRATION_STARTED, 1),
        (MIGRATION_ENDED, 0),
        (MIGRATION_ENDED, 1),
    ]


async def test_an_exception_stops_the_run() -> None:
    recorder = RecordingMigrationRecorder()
    migrator = FailingMigrator(failing_fields={"owner"})

    with pytest.raises(RuntimeError, match=r"^migration failed: owner$"):
        await _runner(migrator=migrator, recorder=recorder).run(
            data=_data(migrations=[CAR_OWNER_REMOVE, CAR_COLOR_ADD])
        )

    assert migrator.events == [(START, "TestingCar", "owner")]
    assert [call.method for call in recorder.calls] == [REGISTER, MIGRATION_STARTED]


async def test_no_migrations_registers_nothing() -> None:
    recorder = RecordingMigrationRecorder()

    errors = await _runner(migrator=RecordingMigrator(errors_by_field={}), recorder=recorder).run(
        data=_data(migrations=[])
    )

    assert errors == []
    assert recorder.calls == []


async def test_an_exception_waits_for_running_migrations_and_starts_no_new_one() -> None:
    recorder = RecordingMigrationRecorder()
    migrator = FailingMigrator(failing_fields={"owner"})

    with pytest.raises(RuntimeError, match=r"^migration failed: owner$"):
        await _runner(migrator=migrator, recorder=recorder).run(
            data=_data(migrations=[CAR_OWNER_REMOVE, PHYSICAL_DUPLEX_REMOVE, PHYSICAL_SPEED_REMOVE])
        )

    assert asyncio.all_tasks() == {asyncio.current_task()}
    assert migrator.events == [
        (START, "TestingCar", "owner"),
        (START, "TestingPhysicalInterface", "duplex"),
        (END, "TestingPhysicalInterface", "duplex"),
    ]
    assert [(call.method, call.arguments["position"]) for call in recorder.calls if call.method != REGISTER] == [
        (MIGRATION_STARTED, 0),
        (MIGRATION_STARTED, 1),
        (MIGRATION_ENDED, 1),
    ]


async def test_an_error_starts_no_new_migration_in_other_groups() -> None:
    migrator = RecordingMigrator(errors_by_field={"owner": ["boom"]})

    errors = await _runner(migrator=migrator).run(
        data=_data(migrations=[CAR_OWNER_REMOVE, PHYSICAL_DUPLEX_REMOVE, PHYSICAL_SPEED_REMOVE])
    )

    assert errors == ["boom"]
    assert migrator.events == [
        (START, "TestingCar", "owner"),
        (START, "TestingPhysicalInterface", "duplex"),
        (END, "TestingCar", "owner"),
        (END, "TestingPhysicalInterface", "duplex"),
    ]


async def test_a_failed_record_of_the_start_of_a_migration_raises_before_the_migration_runs() -> None:
    migrator = RecordingMigrator(errors_by_field={})
    recorder = FailingMigrationRecorder(failing_positions={2})

    with pytest.raises(RuntimeError, match=r"^record write failed: 2$"):
        await _runner(migrator=migrator, recorder=recorder).run(
            data=_data(migrations=[CAR_OWNER_REMOVE, PHYSICAL_DUPLEX_REMOVE, PHYSICAL_SPEED_REMOVE])
        )

    assert asyncio.all_tasks() == {asyncio.current_task()}
    assert migrator.events == [
        (START, "TestingCar", "owner"),
        (START, "TestingPhysicalInterface", "duplex"),
        (END, "TestingCar", "owner"),
        (END, "TestingPhysicalInterface", "duplex"),
    ]
    assert [call.arguments["position"] for call in recorder.calls if call.method == MIGRATION_ENDED] == [0, 1]


async def test_a_step_that_is_no_longer_running_resolves_no_scope_and_starts_no_migration() -> None:
    migrator = RecordingMigrator(errors_by_field={})
    recorder = EndedStepMigrationRecorder(step_id=ENDED_STEP_ID)
    scope_resolver = RecordingNodeScopeResolver(node_ids=[])

    with pytest.raises(SchemaChangeStepNotRunningError, match=rf"^The step {ENDED_STEP_ID} is no longer running"):
        await _runner(migrator=migrator, recorder=recorder, scope_resolver=scope_resolver).run(
            data=_data(migrations=[CAR_COLOR_ADD], node_scope=BranchDiffNodesScope(diff_branch="branch2"))
        )

    assert [call.method for call in recorder.calls] == [REGISTER]
    assert scope_resolver.scopes == []
    assert migrator.events == []


SCOPE_NODE_IDS = ["17d6a2a0-0000-4000-8000-000000000001", "17d6a2a0-0000-4000-8000-000000000002"]


async def test_scope_is_resolved_once_and_its_nodes_are_given_to_each_migration() -> None:
    migrator = RecordingMigrator(errors_by_field={})
    scope_resolver = RecordingNodeScopeResolver(node_ids=SCOPE_NODE_IDS)
    node_scope = BranchDiffNodesScope(diff_branch="branch-1")

    errors = await _runner(migrator=migrator, scope_resolver=scope_resolver).run(
        data=_data(migrations=[CAR_COLOR_ADD, PHYSICAL_SPEED_ADD, CAR_OWNER_REMOVE], node_scope=node_scope)
    )

    assert errors == []
    assert scope_resolver.scopes == [node_scope]
    assert migrator.node_ids_by_field == {"color": SCOPE_NODE_IDS, "speed": SCOPE_NODE_IDS, "owner": SCOPE_NODE_IDS}


async def test_no_scope_is_resolved_and_each_migration_is_given_no_node_without_a_scope() -> None:
    migrator = RecordingMigrator(errors_by_field={})
    scope_resolver = RecordingNodeScopeResolver(node_ids=SCOPE_NODE_IDS)

    errors = await _runner(migrator=migrator, scope_resolver=scope_resolver).run(
        data=_data(migrations=[CAR_COLOR_ADD, PHYSICAL_SPEED_ADD])
    )

    assert errors == []
    assert scope_resolver.scopes == []
    assert migrator.node_ids_by_field == {"color": None, "speed": None}


async def test_no_scope_is_resolved_without_a_migration() -> None:
    scope_resolver = RecordingNodeScopeResolver(node_ids=SCOPE_NODE_IDS)

    errors = await _runner(migrator=RecordingMigrator(errors_by_field={}), scope_resolver=scope_resolver).run(
        data=_data(migrations=[], node_scope=BranchDiffNodesScope(diff_branch="branch-1"))
    )

    assert errors == []
    assert scope_resolver.scopes == []
