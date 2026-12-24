"""The bulk recompute writer persists all three derived-value families, and the dispatcher stamps and returns its writes."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING

import pytest
from prefect import flow

from infrahub import lock
from infrahub.core.constants.schema import DISPLAY_LABEL_ATTRIBUTE_NAME, HFID_ATTRIBUTE_NAME
from infrahub.core.manager import NodeManager
from infrahub.core.merge.recompute_coalescing import (
    CoalescedRecomputeBuilder,
    CoalescedRecomputeSubmitter,
    RecomputeChainSubmitter,
)
from infrahub.core.node import Node
from infrahub.core.recompute.bulk_write import (
    AttributeValueWrite,
    BulkRecomputeWriter,
    WrittenNode,
)
from infrahub.core.recompute.dispatch import BulkRecomputeDispatcher
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.events.constants import NodeMutationOrigin
from infrahub.events.models import EventBranchContext, EventContext
from infrahub.events.node_action import NodeUpdatedEvent
from infrahub.git.writeback.store import WritebackIntentStore
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.python_target_sources import RecordingPythonTargetResolver
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.merge_recompute.dataset import (
    PROFILE_NODE_KIND,
    PROFILE_PEER_KIND,
    build_profile_schema,
)
from tests.helpers.regeneration_barrier import regeneration_barrier
from tests.helpers.schema import CASCADE_NODE, CASCADE_SCHEMA, save_schema

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.merge.regeneration_barrier import RegenerationBarrier
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from infrahub.services.adapters.event import InfrahubEventService
    from infrahub.services.adapters.workflow import InfrahubWorkflow


def _event_context() -> EventContext:
    return EventContext(branch=EventBranchContext(name="main"), account_id="")


def _barrier(db: InfrahubDatabase) -> RegenerationBarrier:
    default_branch = registry.get_branch_from_registry()
    return regeneration_barrier(
        state=WritebackIntentStore(
            db=db, lock_registry=lock.registry, default_branch=default_branch, clock=partial(datetime.now, UTC)
        ),
        default_branch_name=default_branch.name,
    )


def _dispatcher(
    db: InfrahubDatabase,
    event_service: InfrahubEventService,
    workflow: InfrahubWorkflow,
    schema_branch: SchemaBranch,
    coalesced: bool = True,
) -> BulkRecomputeDispatcher:
    chain = None
    if coalesced:
        chain = RecomputeChainSubmitter(
            builder=CoalescedRecomputeBuilder(schema_branch=schema_branch),
            submitter=CoalescedRecomputeSubmitter(workflow=workflow),
            python_resolver=RecordingPythonTargetResolver(targets=[]),
            barrier=_barrier(db),
        )
    return BulkRecomputeDispatcher(
        db=db,
        writer=BulkRecomputeWriter(db=db, event_service=event_service),
        chain=chain,
    )


async def _make_node(db: InfrahubDatabase, branch: Branch, name: str, peer_name: str) -> Node:
    peer = await Node.init(db=db, schema=PROFILE_PEER_KIND, branch=branch)
    await peer.new(db=db, name=peer_name)
    await peer.save(db=db)
    node = await Node.init(db=db, schema=PROFILE_NODE_KIND, branch=branch)
    await node.new(db=db, name=name, peer=peer)
    await node.save(db=db)
    return node


@pytest.fixture(scope="class")
async def branch_with_schema(
    db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_models_schema_scope_class: SchemaBranch
) -> Branch:
    """The default branch, with the kinds that the tests write stored once for the class."""
    await save_schema(db=db, schema=SchemaRoot(nodes=[*build_profile_schema().nodes, *CASCADE_SCHEMA.nodes]))
    return default_branch_scope_class


class TestBulkRecomputeWriter:
    """Each test writes nodes of its own on the schema that the class shares."""

    async def test_bulk_writer_persists_all_three_families_and_emits_one_event_per_node(
        self, db: InfrahubDatabase, branch_with_schema: Branch
    ) -> None:
        node = await _make_node(db=db, branch=branch_with_schema, name="families", peer_name="families-peer")

        recorder = MemoryInfrahubEvent()
        writer = BulkRecomputeWriter(db=db, event_service=recorder)

        written = await writer.write(
            branch=branch_with_schema,
            writes=[
                AttributeValueWrite(node_id=node.id, field=DISPLAY_LABEL_ATTRIBUTE_NAME, value="custom label"),
                AttributeValueWrite(node_id=node.id, field=HFID_ATTRIBUTE_NAME, value=["custom-hfid"]),
                AttributeValueWrite(node_id=node.id, field="summary", value="custom summary"),
            ],
            context=_event_context(),
        )

        assert len(written) == 1
        assert written[0].node_id == node.id
        assert written[0].kind == PROFILE_NODE_KIND
        assert set(written[0].fields) == {DISPLAY_LABEL_ATTRIBUTE_NAME, HFID_ATTRIBUTE_NAME, "summary"}

        reloaded = await NodeManager.get_one(db=db, id=node.id, branch=branch_with_schema)
        assert reloaded is not None
        assert await reloaded.get_display_label(db=db) == "custom label"
        assert await reloaded.get_hfid(db=db) == ["custom-hfid"]
        assert reloaded.summary.value == "custom summary"

        # One event per node even though three fields were written, carrying every changed field, live
        # origin by default so cross-node readers recompute from it.
        assert len(recorder.events) == 1
        event = recorder.events[0]
        assert isinstance(event, NodeUpdatedEvent)
        assert event.node_id == node.id
        assert set(event.fields) == {DISPLAY_LABEL_ATTRIBUTE_NAME, HFID_ATTRIBUTE_NAME, "summary"}
        assert event.meta.origin is NodeMutationOrigin.LIVE

    async def test_bulk_writer_groups_writes_across_many_nodes(
        self, db: InfrahubDatabase, branch_with_schema: Branch
    ) -> None:
        nodes = [
            await _make_node(db=db, branch=branch_with_schema, name=f"chunk-{i}", peer_name=f"chunk-peer-{i}")
            for i in range(5)
        ]

        recorder = MemoryInfrahubEvent()
        writer = BulkRecomputeWriter(db=db, event_service=recorder, transaction_chunk_size=2)

        written = await writer.write(
            branch=branch_with_schema,
            writes=[
                AttributeValueWrite(node_id=n.id, field=DISPLAY_LABEL_ATTRIBUTE_NAME, value=f"label-{i}")
                for i, n in enumerate(nodes)
            ],
            context=_event_context(),
        )

        assert len(written) == 5
        # One event per node even though the writes spanned several transaction chunks.
        assert len(recorder.events) == 5
        for index, node in enumerate(nodes):
            reloaded = await NodeManager.get_one(db=db, id=node.id, branch=branch_with_schema)
            assert reloaded is not None
            assert await reloaded.get_display_label(db=db) == f"label-{index}"

    async def test_bulk_writer_stamps_recompute_origin_so_per_node_automations_skip_it(
        self, db: InfrahubDatabase, branch_with_schema: Branch
    ) -> None:
        node = await _make_node(db=db, branch=branch_with_schema, name="origin", peer_name="origin-peer")

        recorder = MemoryInfrahubEvent()
        writer = BulkRecomputeWriter(db=db, event_service=recorder)

        await writer.write(
            branch=branch_with_schema,
            writes=[AttributeValueWrite(node_id=node.id, field=DISPLAY_LABEL_ATTRIBUTE_NAME, value="custom label")],
            context=_event_context(),
            origin=NodeMutationOrigin.RECOMPUTE,
        )

        assert len(recorder.events) == 1
        # The per-node recompute automations match the live origin, so a recompute origin excludes them
        # while other consumers still receive the event.
        assert recorder.events[0].meta.origin is NodeMutationOrigin.RECOMPUTE

    async def test_bulk_writer_persists_only_the_changed_nodes_in_a_mixed_batch(
        self, db: InfrahubDatabase, branch_with_schema: Branch
    ) -> None:
        """In a batch mixing changed and unchanged values, only the changed nodes are written and announced.

        No-op suppression is per node, so a node whose recomputed value already matches must be skipped
        without suppressing its neighbours, and every node in the batch must end with the correct value.
        """
        nodes = [
            await _make_node(db=db, branch=branch_with_schema, name=f"mixed-{i}", peer_name=f"mixed-peer-{i}")
            for i in range(3)
        ]

        # Give the middle node the value it will be asked to write again, so that one write is a no-op.
        seed = BulkRecomputeWriter(db=db, event_service=MemoryInfrahubEvent())
        await seed.write(
            branch=branch_with_schema,
            writes=[AttributeValueWrite(node_id=nodes[1].id, field=DISPLAY_LABEL_ATTRIBUTE_NAME, value="steady")],
            context=_event_context(),
        )

        recorder = MemoryInfrahubEvent()
        writer = BulkRecomputeWriter(db=db, event_service=recorder)
        written = await writer.write(
            branch=branch_with_schema,
            writes=[
                AttributeValueWrite(node_id=nodes[0].id, field=DISPLAY_LABEL_ATTRIBUTE_NAME, value="changed-0"),
                AttributeValueWrite(node_id=nodes[1].id, field=DISPLAY_LABEL_ATTRIBUTE_NAME, value="steady"),
                AttributeValueWrite(node_id=nodes[2].id, field=DISPLAY_LABEL_ATTRIBUTE_NAME, value="changed-2"),
            ],
            context=_event_context(),
        )

        # Only the two nodes whose value actually changed are returned to chain and get an event.
        assert {node.node_id for node in written} == {nodes[0].id, nodes[2].id}
        assert {event.node_id for event in recorder.events} == {nodes[0].id, nodes[2].id}

        # Every node holds the correct value, including the one that was left unchanged.
        for node, expected in ((nodes[0], "changed-0"), (nodes[1], "steady"), (nodes[2], "changed-2")):
            reloaded = await NodeManager.get_one(db=db, id=node.id, branch=branch_with_schema)
            assert reloaded is not None
            assert await reloaded.get_display_label(db=db) == expected

    async def test_bulk_writer_persists_a_changed_field_when_another_on_the_node_is_a_no_op(
        self, db: InfrahubDatabase, branch_with_schema: Branch
    ) -> None:
        """A node changed in one field but not another is still saved, and both fields end correct."""
        node = await _make_node(db=db, branch=branch_with_schema, name="partial", peer_name="partial-peer")

        # Seed the display label so re-writing the same value is a no-op for that one field.
        seed = BulkRecomputeWriter(db=db, event_service=MemoryInfrahubEvent())
        await seed.write(
            branch=branch_with_schema,
            writes=[AttributeValueWrite(node_id=node.id, field=DISPLAY_LABEL_ATTRIBUTE_NAME, value="steady")],
            context=_event_context(),
        )

        recorder = MemoryInfrahubEvent()
        writer = BulkRecomputeWriter(db=db, event_service=recorder)
        written = await writer.write(
            branch=branch_with_schema,
            writes=[
                AttributeValueWrite(node_id=node.id, field=DISPLAY_LABEL_ATTRIBUTE_NAME, value="steady"),
                AttributeValueWrite(node_id=node.id, field="summary", value="changed"),
            ],
            context=_event_context(),
        )

        # summary changed, so the node is written and gets one event even though display_label held.
        assert [item.node_id for item in written] == [node.id]
        assert len(recorder.events) == 1
        assert recorder.events[0].node_id == node.id

        reloaded = await NodeManager.get_one(db=db, id=node.id, branch=branch_with_schema)
        assert reloaded is not None
        assert await reloaded.get_display_label(db=db) == "steady"
        assert reloaded.summary.value == "changed"

    async def test_bulk_writer_reports_fields_cascaded_by_the_save(
        self, db: InfrahubDatabase, branch_with_schema: Branch
    ) -> None:
        """A write that cascades same-node derived values reports them too, so they can chain.

        Writing ``code`` re-renders both the display label and the hfid (each reads it) in the same save.
        If the writer reported only the requested field, a cross-node reader of either would never chain
        on the coalesced pass. Covers both branches of the writer's field apply (display/hfid and generic).
        """
        node = await Node.init(db=db, schema=CASCADE_NODE.kind, branch=branch_with_schema)
        await node.new(db=db, name="cascade")
        await node.save(db=db)

        recorder = MemoryInfrahubEvent()
        writer = BulkRecomputeWriter(db=db, event_service=recorder)
        written = await writer.write(
            branch=branch_with_schema,
            writes=[AttributeValueWrite(node_id=node.id, field="code", value="override")],
            context=_event_context(),
        )

        # Both the written record and the event carry every cascaded field, not only the requested one.
        assert len(written) == 1
        assert set(written[0].fields) == {"code", DISPLAY_LABEL_ATTRIBUTE_NAME, HFID_ATTRIBUTE_NAME}
        assert set(recorder.events[0].fields) == {"code", DISPLAY_LABEL_ATTRIBUTE_NAME, HFID_ATTRIBUTE_NAME}

        reloaded = await NodeManager.get_one(db=db, id=node.id, branch=branch_with_schema)
        assert reloaded is not None
        assert reloaded.code.value == "override"
        assert await reloaded.get_display_label(db=db) == "override"
        assert await reloaded.get_hfid(db=db) == ["override"]

    async def test_dispatch_returns_without_writing_when_branch_is_gone(
        self, db: InfrahubDatabase, branch_with_schema: Branch
    ) -> None:
        """A branch deleted between the reader query and the write leaves nothing persisted or dispatched.

        The dispatcher resolves the branch after tagging the run; a missing branch is the grace path, and
        it must return before any write, event, or chained workflow.
        """
        node = await _make_node(db=db, branch=branch_with_schema, name="gone", peer_name="gone-peer")

        event_recorder = MemoryInfrahubEvent()
        workflow_recorder = WorkflowRecorder()
        schema_branch = registry.schema.get_schema_branch(name=branch_with_schema.name)

        dispatcher = _dispatcher(
            db=db, event_service=event_recorder, workflow=workflow_recorder, schema_branch=schema_branch
        )

        returned: list[WrittenNode] = []

        @flow(name="test-dispatch-branch-gone")
        async def _run() -> None:
            returned.extend(
                await dispatcher.dispatch(
                    writes=[AttributeValueWrite(node_id=node.id, field=DISPLAY_LABEL_ATTRIBUTE_NAME, value="ignored")],
                    branch_name="branch-that-was-deleted",
                    context=_event_context(),
                    recompute_depth=0,
                )
            )

        await _run()

        # The grace path is reached after tagging but before any write, so nothing is persisted.
        assert returned == []
        assert event_recorder.events == []
        assert workflow_recorder.submit_calls == []

        reloaded = await NodeManager.get_one(db=db, id=node.id, branch=branch_with_schema)
        assert reloaded is not None
        assert await reloaded.get_display_label(db=db) != "ignored"

    async def test_dispatch_live_path_stamps_live_and_does_not_chain(
        self, db: InfrahubDatabase, branch_with_schema: Branch
    ) -> None:
        """The live path persists the value, stamps the event live, and never drives the chain.

        A live pass lets the per-node recompute automations carry the next level, so the dispatcher must
        not submit the coalesced chain when ``coalesced`` is False.
        """
        node = await _make_node(db=db, branch=branch_with_schema, name="live", peer_name="live-peer")

        event_recorder = MemoryInfrahubEvent()
        workflow_recorder = WorkflowRecorder()
        schema_branch = registry.schema.get_schema_branch(name=branch_with_schema.name)

        dispatcher = _dispatcher(
            db=db,
            event_service=event_recorder,
            workflow=workflow_recorder,
            schema_branch=schema_branch,
            coalesced=False,
        )

        returned: list[WrittenNode] = []

        @flow(name="test-dispatch-live")
        async def _run() -> None:
            writes = [AttributeValueWrite(node_id=node.id, field=DISPLAY_LABEL_ATTRIBUTE_NAME, value="live label")]
            returned.extend(
                await dispatcher.dispatch(
                    writes=writes, branch_name=branch_with_schema.name, context=_event_context(), recompute_depth=0
                )
            )
            # The same value again is a no-op save, so the dispatcher reports nothing written.
            returned.extend(
                await dispatcher.dispatch(
                    writes=writes, branch_name=branch_with_schema.name, context=_event_context(), recompute_depth=0
                )
            )

        await _run()

        # The dispatcher hands back what the writer saved: the first pass only.
        assert [(item.node_id, item.kind) for item in returned] == [(node.id, PROFILE_NODE_KIND)]

        # The value is persisted.
        reloaded = await NodeManager.get_one(db=db, id=node.id, branch=branch_with_schema)
        assert reloaded is not None
        assert await reloaded.get_display_label(db=db) == "live label"

        # The event carries the live origin so cross-node readers still recompute from it.
        assert len(event_recorder.events) == 1
        assert event_recorder.events[0].meta.origin is NodeMutationOrigin.LIVE

        # A live pass never drives the coalesced chain; that guards against an inverted ``if coalesced``.
        assert workflow_recorder.submit_calls == []
