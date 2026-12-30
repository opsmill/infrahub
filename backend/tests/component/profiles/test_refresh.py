from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING

import pytest
from neo4j.exceptions import DatabaseError as Neo4jDatabaseError
from neo4j.exceptions import SessionExpired, TransientError

from infrahub import config, lock
from infrahub.core.constants import MetadataOptions, RelationshipCardinality, RelationshipKind
from infrahub.core.manager import NodeManager
from infrahub.core.merge.recompute_coalescing import (
    CoalescedRecomputeBuilder,
    CoalescedRecomputeSubmitter,
    RecomputeChainSubmitter,
)
from infrahub.core.node import Node
from infrahub.core.node.create import create_node
from infrahub.core.ownership.models import (
    NODE_SOURCES_HOLDER,
    NODE_TARGET_SOURCES_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
    StoredOwnerState,
)
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.timestamp import Timestamp
from infrahub.events.constants import NodeMutationOrigin
from infrahub.events.models import EventBranchContext, EventContext
from infrahub.events.node_action import NodeUpdatedEvent
from infrahub.exceptions import DatabaseError, ValidationError
from infrahub.git.writeback.store import WritebackIntentStore
from infrahub.profiles.node_applier import NodeProfilesApplier
from infrahub.profiles.refresh import NodeProfilesRefresher
from infrahub.workflows.catalogue import DISPLAY_LABELS_PROCESS_JINJA2
from tests.adapters.event import FailingInfrahubEvent, MemoryInfrahubEvent
from tests.adapters.python_target_sources import RecordingPythonTargetResolver
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.regeneration_barrier import regeneration_barrier
from tests.helpers.schema import load_schema

if TYPE_CHECKING:
    from collections.abc import Collection

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

ROOM_KIND = "TestRoom"
SERVER_KIND = "TestServer"
PORT_KIND = "TestPort"

ROOM = NodeSchema(
    name="Room",
    namespace="Test",
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
)
SERVER = NodeSchema(
    name="Server",
    namespace="Test",
    attributes=[
        AttributeSchema(name="name", kind="Text", unique=True),
        AttributeSchema(name="role", kind="Text", optional=True),
    ],
    relationships=[
        RelationshipSchema(
            name="room",
            peer=ROOM_KIND,
            kind=RelationshipKind.ATTRIBUTE,
            optional=True,
            cardinality=RelationshipCardinality.ONE,
        )
    ],
)
PORT = NodeSchema(
    name="Port",
    namespace="Test",
    display_label="{{ name__value }} on {{ server__role__value }}",
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    relationships=[
        RelationshipSchema(
            name="server",
            peer=SERVER_KIND,
            kind=RelationshipKind.GENERIC,
            optional=False,
            cardinality=RelationshipCardinality.ONE,
        )
    ],
)

RACK = NodeSchema(
    name="Rack",
    namespace="Test",
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    relationships=[
        RelationshipSchema(
            name="room",
            peer=ROOM_KIND,
            kind=RelationshipKind.GENERIC,
            optional=False,
            cardinality=RelationshipCardinality.ONE,
        )
    ],
)


@dataclass(frozen=True)
class ServerDataset:
    room_id: str
    server_ids: list[str]
    port_ids: list[str]
    profile_id: str


@dataclass(frozen=True)
class RefresherDoubles:
    refresher: NodeProfilesRefresher
    events: MemoryInfrahubEvent
    workflow: WorkflowRecorder
    resolver: RecordingPythonTargetResolver


@pytest.fixture
async def server_schema(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    await load_schema(db=db, schema=SchemaRoot(nodes=[ROOM, SERVER, PORT]), branch_name=default_branch.name)


@pytest.fixture
async def rack_schema(db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch) -> None:
    await load_schema(db=db, schema=SchemaRoot(nodes=[ROOM, RACK]), branch_name=default_branch.name)


async def _create(db: InfrahubDatabase, kind: str, **data: object) -> Node:
    node = await Node.init(db=db, schema=kind)
    await node.new(db=db, **data)
    await node.save(db=db)
    return node


async def _create_servers(db: InfrahubDatabase, count: int, profile_sets_room: bool = True) -> ServerDataset:
    """Servers linked to one profile that sets their role, and their room if asked, with no profile value applied yet."""
    room = await _create(db=db, kind=ROOM_KIND, name=f"room-{count}")
    profile_values: dict[str, object] = {"role": "role-1"}
    if profile_sets_room:
        profile_values["room"] = room
    profile = await _create(
        db=db, kind=f"Profile{SERVER_KIND}", profile_name=f"profile-{count}", profile_priority=1000, **profile_values
    )
    server_ids = []
    port_ids = []
    for idx in range(count):
        server = await _create(db=db, kind=SERVER_KIND, name=f"server-{count}-{idx}", profiles=[profile])
        port = await _create(db=db, kind=PORT_KIND, name=f"port-{count}-{idx}", server=server)
        server_ids.append(server.id)
        port_ids.append(port.id)
    return ServerDataset(room_id=room.id, server_ids=server_ids, port_ids=port_ids, profile_id=profile.id)


def _context(branch: Branch) -> EventContext:
    return EventContext(branch=EventBranchContext(name=branch.name, id=str(branch.uuid)), account_id="account-1")


def _refresher(
    db: InfrahubDatabase,
    branch: Branch,
    applier_class: type[NodeProfilesApplier] = NodeProfilesApplier,
    transaction_chunk_size: int = 100,
    event_service: MemoryInfrahubEvent | None = None,
) -> RefresherDoubles:
    events = event_service if event_service is not None else MemoryInfrahubEvent()
    workflow = WorkflowRecorder()
    resolver = RecordingPythonTargetResolver(targets=[])
    chain = RecomputeChainSubmitter(
        builder=CoalescedRecomputeBuilder(schema_branch=registry.schema.get_schema_branch(name=branch.name)),
        submitter=CoalescedRecomputeSubmitter(workflow=workflow),
        python_resolver=resolver,
        barrier=regeneration_barrier(
            state=WritebackIntentStore(
                db=db, lock_registry=lock.registry, default_branch=branch, clock=partial(datetime.now, UTC)
            ),
            default_branch_name=branch.name,
        ),
    )
    refresher = NodeProfilesRefresher(
        db=db,
        event_service=events,
        chain=chain,
        applier_class=applier_class,
        transaction_chunk_size=transaction_chunk_size,
    )
    return RefresherDoubles(refresher=refresher, events=events, workflow=workflow, resolver=resolver)


async def _role_and_room(db: InfrahubDatabase, branch: Branch, node_id: str) -> tuple[str | None, str | None]:
    server = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
    room = await server.get_relationship(name="room").get_peer(db=db)
    return server.get_attribute(name="role").value, room.id if room else None


async def test_refresh_applies_the_profiles_and_recomputes_their_readers(
    db: InfrahubDatabase, default_branch: Branch, server_schema: None
) -> None:
    dataset = await _create_servers(db=db, count=2)
    doubles = _refresher(db=db, branch=default_branch)

    failed_node_ids = await doubles.refresher.refresh(
        branch=default_branch, node_ids=dataset.server_ids, context=_context(branch=default_branch)
    )

    assert failed_node_ids == []
    assert [await _role_and_room(db=db, branch=default_branch, node_id=node_id) for node_id in dataset.server_ids] == [
        ("role-1", dataset.room_id),
        ("role-1", dataset.room_id),
    ]
    assert [(type(event), event.node_id, event.fields, event.meta.origin) for event in doubles.events.events] == [
        (NodeUpdatedEvent, node_id, ["role", "room"], NodeMutationOrigin.RECOMPUTE) for node_id in dataset.server_ids
    ]
    assert [
        (
            sorted(event.changelog.updated_fields),
            event.changelog.relationships["room"].model_dump(include={"peer_id", "peer_id_previous"}),
        )
        for event in doubles.events.events
        if isinstance(event, NodeUpdatedEvent)
    ] == [(["role", "room"], {"peer_id": dataset.room_id, "peer_id_previous": None})] * 2
    assert [call.node_ids for call in doubles.resolver.calls] == [tuple(dataset.server_ids)]
    assert [
        (
            call["parameters"]["node_kind"],
            call["parameters"]["target_kind"],
            sorted(call["parameters"]["object_ids"]),
            call["parameters"]["recompute_depth"],
        )
        for call in doubles.workflow.get_submit_calls_for(DISPLAY_LABELS_PROCESS_JINJA2)
    ] == [(SERVER_KIND, PORT_KIND, sorted(dataset.server_ids), 1)]


async def test_refresh_gives_the_sources_of_the_profile_and_clears_those_that_it_stops_giving(
    db: InfrahubDatabase, default_branch: Branch, server_schema: None
) -> None:
    """The room stands for a source, because the refresh does not check the kinds of the stored sources."""
    dataset = await _create_servers(db=db, count=1)
    server_id, source_id = dataset.server_ids[0], dataset.room_id
    repository = OwnershipRepository(db=db, branch=default_branch, at=None)
    given_role = HolderKey(vertex=HolderVertex.TARGET_SET, holds=HolderList.SOURCES, attribute="role")
    role_sources = given_role.receiving()

    async def give(owner_ids: tuple[str, ...] | None) -> None:
        for holder in (NODE_TARGET_SOURCES_HOLDER, given_role):
            await repository.write(
                node_id=dataset.profile_id,
                holder=holder,
                state=StoredOwnerState(owner_ids=owner_ids),
                write_branch=default_branch,
                at=Timestamp(),
                user_id="account-1",
            )

    async def refresh_and_read() -> tuple[set[str], set[str]]:
        doubles = _refresher(db=db, branch=default_branch)
        assert (
            await doubles.refresher.refresh(
                branch=default_branch, node_ids=[server_id], context=_context(branch=default_branch)
            )
            == []
        )
        stored = (await repository.read(node_ids=[server_id], attributes=True))[server_id]
        return set(stored.get(NODE_SOURCES_HOLDER).owner_ids or ()), set(stored.get(role_sources).owner_ids or ())

    await give(owner_ids=(source_id,))
    assert await refresh_and_read() == ({source_id, dataset.profile_id}, {source_id, dataset.profile_id})

    await give(owner_ids=None)
    assert await refresh_and_read() == (set(), {dataset.profile_id})


@pytest.mark.parametrize(
    "profile_deleted", [pytest.param(False, id="profile_drops_the_node"), pytest.param(True, id="profile_deleted")]
)
async def test_refresh_clears_the_sources_of_the_profile_that_starts_it(
    db: InfrahubDatabase, default_branch: Branch, server_schema: None, profile_deleted: bool
) -> None:
    """The profile sets no relationship, so no link of the server names the profile that the server loses."""
    dataset = await _create_servers(db=db, count=1, profile_sets_room=False)
    server_id, source_id = dataset.server_ids[0], dataset.room_id
    repository = OwnershipRepository(db=db, branch=default_branch, at=None)
    await repository.write(
        node_id=dataset.profile_id,
        holder=NODE_TARGET_SOURCES_HOLDER,
        state=StoredOwnerState(owner_ids=(source_id,)),
        write_branch=default_branch,
        at=Timestamp(),
        user_id="account-1",
    )

    async def refresh_and_read(known_profile_ids: list[str]) -> set[str]:
        doubles = _refresher(db=db, branch=default_branch)
        assert (
            await doubles.refresher.refresh(
                branch=default_branch,
                node_ids=[server_id],
                context=_context(branch=default_branch),
                known_profile_ids=known_profile_ids,
            )
            == []
        )
        stored = (await repository.read(node_ids=[server_id]))[server_id]
        return set(stored.get(NODE_SOURCES_HOLDER).owner_ids or ())

    assert await refresh_and_read(known_profile_ids=[]) == {source_id, dataset.profile_id}

    profile = await NodeManager.get_one(db=db, id=dataset.profile_id, branch=default_branch, raise_on_error=True)
    if profile_deleted:
        await profile.delete(db=db)
    else:
        await profile.get_relationship(name="related_nodes").update(db=db, data=[])
        await profile.save(db=db)

    assert await refresh_and_read(known_profile_ids=[dataset.profile_id]) == set()


async def test_refresh_of_unchanged_nodes_sends_no_event_and_no_recompute(
    db: InfrahubDatabase, default_branch: Branch, server_schema: None
) -> None:
    dataset = await _create_servers(db=db, count=2)
    await _refresher(db=db, branch=default_branch).refresher.refresh(
        branch=default_branch, node_ids=dataset.server_ids, context=_context(branch=default_branch)
    )
    doubles = _refresher(db=db, branch=default_branch)

    failed_node_ids = await doubles.refresher.refresh(
        branch=default_branch, node_ids=dataset.server_ids, context=_context(branch=default_branch)
    )

    assert failed_node_ids == []
    assert doubles.events.events == []
    assert doubles.resolver.calls == []
    assert doubles.workflow.submit_calls == []


async def test_refresh_reports_a_relationship_that_a_profile_no_longer_sets(
    db: InfrahubDatabase, default_branch: Branch, server_schema: None
) -> None:
    dataset = await _create_servers(db=db, count=2)
    await _refresher(db=db, branch=default_branch).refresher.refresh(
        branch=default_branch, node_ids=dataset.server_ids, context=_context(branch=default_branch)
    )
    server = await NodeManager.get_one(db=db, id=dataset.server_ids[0], branch=default_branch, raise_on_error=True)
    profile_id = (await server.get_relationship(name="profiles").get_relationships(db=db))[0].peer_id
    profile = await NodeManager.get_one(db=db, id=profile_id, branch=default_branch, raise_on_error=True)
    await profile.get_relationship(name="room").update(db=db, data=None)
    await profile.save(db=db)
    doubles = _refresher(db=db, branch=default_branch)

    failed_node_ids = await doubles.refresher.refresh(
        branch=default_branch, node_ids=dataset.server_ids, context=_context(branch=default_branch)
    )

    assert failed_node_ids == []
    assert [await _role_and_room(db=db, branch=default_branch, node_id=node_id) for node_id in dataset.server_ids] == [
        ("role-1", None),
        ("role-1", None),
    ]
    assert [(event.node_id, event.fields) for event in doubles.events.events] == [
        (node_id, ["room"]) for node_id in dataset.server_ids
    ]
    assert [
        (
            event.changelog.updated_fields,
            event.changelog.relationships["room"].model_dump(include={"peer_id", "peer_id_previous"}),
        )
        for event in doubles.events.events
        if isinstance(event, NodeUpdatedEvent)
    ] == [(["room"], {"peer_id": None, "peer_id_previous": dataset.room_id})] * 2


async def test_refresh_skips_a_node_whose_required_relationship_its_profile_no_longer_sets(
    db: InfrahubDatabase, default_branch: Branch, rack_schema: None
) -> None:
    """A Profile change that escapes the refusal of the mutations leaves the node with the old peer of the Profile."""
    room = await _create(db=db, kind=ROOM_KIND, name="room-1")
    profile = await _create(db=db, kind="ProfileTestRack", profile_name="profile-1", profile_priority=1000, room=room)
    rack = await create_node(
        data={"name": "rack-1", "profiles": [{"id": profile.id}]},
        db=db,
        branch=default_branch,
        schema=registry.schema.get_node_schema(name="TestRack", branch=default_branch),
    )
    await profile.get_relationship(name="room").update(db=db, data=None)
    await profile.save(db=db)
    doubles = _refresher(db=db, branch=default_branch)

    failed_node_ids = await doubles.refresher.refresh(
        branch=default_branch, node_ids=[rack.id], context=_context(branch=default_branch)
    )

    assert failed_node_ids == [rack.id]
    assert doubles.events.events == []
    rack = await NodeManager.get_one(
        db=db, id=rack.id, branch=default_branch, include_metadata=MetadataOptions.SOURCE, raise_on_error=True
    )
    assert [
        (rel.peer_id, rel.is_from_profile) for rel in await rack.get_relationship(name="room").get_relationships(db=db)
    ] == [(room.id, True)]


@dataclass
class QueryCountTestCase:
    name: str
    node_count: int
    transaction_chunk_size: int
    chunk_count: int


QUERY_COUNT_TEST_CASES: list[QueryCountTestCase] = [
    QueryCountTestCase(name="two_nodes_one_chunk", node_count=2, transaction_chunk_size=4, chunk_count=1),
    QueryCountTestCase(name="four_nodes_one_chunk", node_count=4, transaction_chunk_size=4, chunk_count=1),
    QueryCountTestCase(name="six_nodes_two_chunks", node_count=6, transaction_chunk_size=4, chunk_count=2),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in QUERY_COUNT_TEST_CASES])
async def test_refresh_reads_the_nodes_and_the_profile_data_once_per_transaction_chunk(
    db: InfrahubDatabase, default_branch: Branch, server_schema: None, test_case: QueryCountTestCase
) -> None:
    # A profile relationship loads its peer for each node, so only the attribute is set here.
    dataset = await _create_servers(db=db, count=test_case.node_count, profile_sets_room=False)
    counting_db = CountingInfrahubDatabase.from_db(db=db)
    doubles = _refresher(db=counting_db, branch=default_branch, transaction_chunk_size=test_case.transaction_chunk_size)

    failed_node_ids = await doubles.refresher.refresh(
        branch=default_branch, node_ids=dataset.server_ids, context=_context(branch=default_branch)
    )

    assert failed_node_ids == []
    assert len(doubles.events.events) == test_case.node_count
    # Each chunk reads its nodes, then the profiles of all of them and their data, once.
    assert counting_db.count_for("node_list_get_info") == 2 * test_case.chunk_count
    assert counting_db.count_for("node_list_get_relationship") == test_case.chunk_count
    assert counting_db.count_for("profile_get_data") == test_case.chunk_count
    # The room of each node is still read on its own, because the applier needs its profile source.
    assert counting_db.count_for("relationship_get_peer") == test_case.node_count


def _failing_applier(failing_node_id: str, error: Exception) -> type[NodeProfilesApplier]:
    class FailingProfilesApplier(NodeProfilesApplier):
        """Raises for one node, after its profile values and relationships are written."""

        async def apply_profiles(
            self,
            node: Node,
            check_sources: bool = False,
            profiles_changed: bool = False,
            known_profile_ids: Collection[str] = (),
            previous_profile_ids: Collection[str] | None = None,
        ) -> list[str]:
            fields = await super().apply_profiles(
                node=node,
                check_sources=check_sources,
                profiles_changed=profiles_changed,
                known_profile_ids=known_profile_ids,
                previous_profile_ids=previous_profile_ids,
            )
            if node.get_id() == failing_node_id:
                raise error
            return fields

    return FailingProfilesApplier


async def test_refresh_skips_only_the_node_whose_profile_application_raises(
    db: InfrahubDatabase, default_branch: Branch, server_schema: None, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="infrahub.tasks")
    dataset = await _create_servers(db=db, count=3)
    failing_node_id = dataset.server_ids[1]
    doubles = _refresher(
        db=db,
        branch=default_branch,
        applier_class=_failing_applier(
            failing_node_id=failing_node_id, error=ValidationError(f"profiles of {failing_node_id} rejected")
        ),
    )

    failed_node_ids = await doubles.refresher.refresh(
        branch=default_branch, node_ids=dataset.server_ids, context=_context(branch=default_branch)
    )

    assert failed_node_ids == [failing_node_id]
    assert [await _role_and_room(db=db, branch=default_branch, node_id=node_id) for node_id in dataset.server_ids] == [
        ("role-1", dataset.room_id),
        (None, None),
        ("role-1", dataset.room_id),
    ]
    assert [event.node_id for event in doubles.events.events] == [dataset.server_ids[0], dataset.server_ids[2]]
    assert [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == "infrahub.tasks" and record.levelno >= logging.WARNING
    ] == [
        (logging.WARNING, f"Skipping the profile refresh of {failing_node_id}: profiles of {failing_node_id} rejected")
    ]


@pytest.fixture
def _three_retries_without_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config.SETTINGS.database, "retry_limit", 3)
    monkeypatch.setattr(config.SETTINGS.database, "retry_base_delay", 0.0)
    monkeypatch.setattr(config.SETTINGS.database, "retry_jitter_max", 0.0)


@pytest.mark.usefixtures("_three_retries_without_delay")
async def test_refresh_does_not_retry_each_node_after_a_chunk_exhausts_its_retries(
    db: InfrahubDatabase, default_branch: Branch, server_schema: None
) -> None:
    dataset = await _create_servers(db=db, count=3)
    failing_node_id = dataset.server_ids[1]
    raised_for: list[str] = []

    class TransientFailingProfilesApplier(NodeProfilesApplier):
        async def apply_profiles(
            self,
            node: Node,
            check_sources: bool = False,
            profiles_changed: bool = False,
            known_profile_ids: Collection[str] = (),
            previous_profile_ids: Collection[str] | None = None,
        ) -> list[str]:
            fields = await super().apply_profiles(
                node=node,
                check_sources=check_sources,
                profiles_changed=profiles_changed,
                known_profile_ids=known_profile_ids,
                previous_profile_ids=previous_profile_ids,
            )
            if node.get_id() == failing_node_id:
                raised_for.append(failing_node_id)
                raise TransientError("lock contention")
            return fields

    doubles = _refresher(db=db, branch=default_branch, applier_class=TransientFailingProfilesApplier)

    with pytest.raises(TransientError, match=r"^lock contention$"):
        await doubles.refresher.refresh(
            branch=default_branch, node_ids=dataset.server_ids, context=_context(branch=default_branch)
        )

    assert raised_for == [failing_node_id] * 3
    assert [await _role_and_room(db=db, branch=default_branch, node_id=node_id) for node_id in dataset.server_ids] == [
        (None, None),
        (None, None),
        (None, None),
    ]
    assert doubles.events.events == []


@dataclass
class DatabaseFailureTestCase:
    name: str
    error: Exception


DATABASE_FAILURE_TEST_CASES: list[DatabaseFailureTestCase] = [
    DatabaseFailureTestCase(name="driver_error", error=SessionExpired("connection lost")),
    DatabaseFailureTestCase(name="neo4j_database_error", error=Neo4jDatabaseError("database failed")),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in DATABASE_FAILURE_TEST_CASES])
async def test_refresh_stops_at_a_database_failure_without_trying_each_node(
    db: InfrahubDatabase, default_branch: Branch, server_schema: None, test_case: DatabaseFailureTestCase
) -> None:
    dataset = await _create_servers(db=db, count=3)
    doubles = _refresher(
        db=db,
        branch=default_branch,
        applier_class=_failing_applier(failing_node_id=dataset.server_ids[1], error=test_case.error),
    )

    with pytest.raises(type(test_case.error), match=rf"^{test_case.error}$"):
        await doubles.refresher.refresh(
            branch=default_branch, node_ids=dataset.server_ids, context=_context(branch=default_branch)
        )

    assert [await _role_and_room(db=db, branch=default_branch, node_id=node_id) for node_id in dataset.server_ids] == [
        (None, None),
        (None, None),
        (None, None),
    ]
    assert doubles.events.events == []


async def test_refresh_recomputes_the_readers_of_committed_chunks_when_a_later_chunk_fails(
    db: InfrahubDatabase, default_branch: Branch, server_schema: None
) -> None:
    dataset = await _create_servers(db=db, count=4)
    doubles = _refresher(
        db=db,
        branch=default_branch,
        applier_class=_failing_applier(
            failing_node_id=dataset.server_ids[2], error=DatabaseError(message="database rejected")
        ),
        transaction_chunk_size=2,
    )

    with pytest.raises(DatabaseError, match=r"^database rejected$"):
        await doubles.refresher.refresh(
            branch=default_branch, node_ids=dataset.server_ids, context=_context(branch=default_branch)
        )

    assert [event.node_id for event in doubles.events.events] == [dataset.server_ids[0], dataset.server_ids[1]]
    assert [
        (
            call["parameters"]["node_kind"],
            call["parameters"]["target_kind"],
            sorted(call["parameters"]["object_ids"]),
            call["parameters"]["recompute_depth"],
        )
        for call in doubles.workflow.get_submit_calls_for(DISPLAY_LABELS_PROCESS_JINJA2)
    ] == [(SERVER_KIND, PORT_KIND, sorted([dataset.server_ids[0], dataset.server_ids[1]]), 1)]


async def test_refresh_recomputes_the_readers_of_a_chunk_whose_event_send_fails(
    db: InfrahubDatabase, default_branch: Branch, server_schema: None
) -> None:
    dataset = await _create_servers(db=db, count=2)
    doubles = _refresher(
        db=db, branch=default_branch, event_service=FailingInfrahubEvent(failing_kind=NodeUpdatedEvent)
    )

    with pytest.raises(RuntimeError, match=r"^NodeUpdatedEvent rejected$"):
        await doubles.refresher.refresh(
            branch=default_branch, node_ids=dataset.server_ids, context=_context(branch=default_branch)
        )

    assert [await _role_and_room(db=db, branch=default_branch, node_id=node_id) for node_id in dataset.server_ids] == [
        ("role-1", dataset.room_id),
        ("role-1", dataset.room_id),
    ]
    assert [
        (
            call["parameters"]["node_kind"],
            call["parameters"]["target_kind"],
            sorted(call["parameters"]["object_ids"]),
            call["parameters"]["recompute_depth"],
        )
        for call in doubles.workflow.get_submit_calls_for(DISPLAY_LABELS_PROCESS_JINJA2)
    ] == [(SERVER_KIND, PORT_KIND, sorted(dataset.server_ids), 1)]


async def test_refresh_reports_a_node_that_does_not_exist(
    db: InfrahubDatabase, default_branch: Branch, server_schema: None
) -> None:
    dataset = await _create_servers(db=db, count=1)
    doubles = _refresher(db=db, branch=default_branch)

    failed_node_ids = await doubles.refresher.refresh(
        branch=default_branch,
        node_ids=["18dab76f-0000-0000-0000-000000000000", dataset.server_ids[0]],
        context=_context(branch=default_branch),
    )

    assert failed_node_ids == ["18dab76f-0000-0000-0000-000000000000"]
    assert await _role_and_room(db=db, branch=default_branch, node_id=dataset.server_ids[0]) == (
        "role-1",
        dataset.room_id,
    )
