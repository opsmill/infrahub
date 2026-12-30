"""Coalesced recompute selection across a multi-level computed-attribute chain, and the submission of each next level.

The derivation needs only a processed schema branch, so these build one in memory.
"""

from __future__ import annotations

from datetime import UTC, datetime

from infrahub.core.merge.recompute_coalescing import (
    COMPUTED_ATTRIBUTE,
    RECOMPUTE_CHAIN_DEPTH_FLOOR,
    AffectedTarget,
    CoalescedRecompute,
    CoalescedRecomputeBuilder,
    CoalescedRecomputeSubmitter,
    CoalescedSubmission,
    MergeChange,
    RecomputeChainSubmitter,
    max_recompute_chain_depth,
)
from infrahub.core.recompute.bulk_write import WrittenNode
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from infrahub.core.schema.computed_attribute import ComputedAttribute, ComputedAttributeKind
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.events.models import EventBranchContext, EventContext
from infrahub.workflows.catalogue import COMPUTED_ATTRIBUTE_PROCESS_JINJA2
from tests.adapters.python_target_sources import RecordingPythonTargetResolver
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.merge_recompute.dataset import build_chain_schema, chain_kind
from tests.helpers.regeneration_barrier import regeneration_barrier
from tests.helpers.schema import CYCLE_A, CYCLE_B, CYCLE_SCHEMA
from tests.unit.git.writeback.fakes import FixedClock, InMemoryDeliveryState

BRANCH = "main"


def _schema_branch(schema: SchemaRoot) -> SchemaBranch:
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=schema)
    schema_branch.process()
    return schema_branch


def _chain_schema_branch(levels: int = 3) -> SchemaBranch:
    return _schema_branch(schema=build_chain_schema(levels=levels))


async def _submit_next_level(
    *, schema_branch: SchemaBranch, written: list[WrittenNode], depth: int
) -> tuple[list[CoalescedSubmission], WorkflowRecorder]:
    """Submit the level after the writes, on a branch where no repository waits for a delivery."""
    recorder = WorkflowRecorder()
    submissions = await RecomputeChainSubmitter(
        builder=CoalescedRecomputeBuilder(schema_branch=schema_branch),
        submitter=CoalescedRecomputeSubmitter(workflow=recorder),
        python_resolver=RecordingPythonTargetResolver(targets=[]),
        barrier=regeneration_barrier(
            state=InMemoryDeliveryState(clock=FixedClock(now=datetime(2026, 10, 8, tzinfo=UTC)), repository_names={}),
            default_branch_name=BRANCH,
        ),
    ).submit(
        written=written,
        branch=BRANCH,
        context=EventContext(branch=EventBranchContext(name=BRANCH), account_id=""),
        depth=depth,
    )
    return submissions, recorder


def _identities(result: CoalescedRecompute) -> set[tuple[str, str, str | None]]:
    return {(target.family, target.target_kind, target.attribute_name) for target in result.targets}


def _lookups(target: AffectedTarget) -> set[tuple[str, str, frozenset[str]]]:
    return {(lookup.source_kind, lookup.filter_key, lookup.source_node_ids) for lookup in target.reader_lookups}


def test_root_change_reaches_only_the_first_hop() -> None:
    """A change confined to the root derives the first reader only; deeper levels are not in the diff."""
    builder = CoalescedRecomputeBuilder(schema_branch=_chain_schema_branch())
    l1, l2 = chain_kind(1), chain_kind(2)
    changes = [MergeChange(node_id="l1-0", kind=l1, action="updated", changed_fields=frozenset({"name"}))]

    result = builder.build(changes=changes, branch="main")

    assert _identities(result) == {(COMPUTED_ATTRIBUTE, l2, "summary")}
    target = next(iter(result.targets))
    assert target.reads_across_relationship is True
    assert _lookups(target) == {(l1, "source__ids", frozenset({"l1-0"}))}


def test_intermediate_change_reaches_the_next_hop() -> None:
    """A diff carrying the intermediate summary derives the next hop, so a branch cascade stays coalesced."""
    builder = CoalescedRecomputeBuilder(schema_branch=_chain_schema_branch())
    l1, l2, l3 = chain_kind(1), chain_kind(2), chain_kind(3)
    changes = [
        MergeChange(node_id="l1-0", kind=l1, action="updated", changed_fields=frozenset({"name"})),
        MergeChange(node_id="l2-0", kind=l2, action="updated", changed_fields=frozenset({"summary"})),
    ]

    result = builder.build(changes=changes, branch="main")

    assert _identities(result) == {
        (COMPUTED_ATTRIBUTE, l2, "summary"),
        (COMPUTED_ATTRIBUTE, l3, "summary"),
    }


def test_full_chain_diff_covers_each_reader_level_once() -> None:
    """A diff carrying every level derives each reader level once, reached only by the level below.

    The l3 change reaches no target because the tip has no reader, so it does not fan out past the
    end of the chain.
    """
    builder = CoalescedRecomputeBuilder(schema_branch=_chain_schema_branch())
    l1, l2, l3 = chain_kind(1), chain_kind(2), chain_kind(3)
    changes = [
        MergeChange(node_id="l1-0", kind=l1, action="updated", changed_fields=frozenset({"name"})),
        MergeChange(node_id="l2-0", kind=l2, action="updated", changed_fields=frozenset({"summary"})),
        MergeChange(node_id="l3-0", kind=l3, action="updated", changed_fields=frozenset({"summary"})),
    ]

    result = builder.build(changes=changes, branch="main")

    targets = {(target.target_kind, target.attribute_name): target for target in result.targets}
    assert set(targets) == {(l2, "summary"), (l3, "summary")}
    assert _lookups(targets[l2, "summary"]) == {(l1, "source__ids", frozenset({"l1-0"}))}
    assert _lookups(targets[l3, "summary"]) == {(l2, "source__ids", frozenset({"l2-0"}))}


def _python_attribute_schema_branch(attributes: int) -> SchemaBranch:
    """A schema whose only computed attributes are Python transforms, one kind carrying them all."""
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(
        schema=SchemaRoot(
            nodes=[
                NodeSchema(
                    name="Widget",
                    namespace="Testing",
                    default_filter="name__value",
                    attributes=[
                        AttributeSchema(name="name", kind="Text", optional=False, unique=True),
                        *[
                            AttributeSchema(
                                name=f"derived_{index}",
                                kind="Text",
                                optional=True,
                                read_only=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.TRANSFORM_PYTHON,
                                    transform=f"transform_{index}",
                                ),
                            )
                            for index in range(attributes)
                        ],
                    ],
                )
            ]
        )
    )
    schema_branch.process()
    return schema_branch


def test_python_attributes_raise_the_chain_bound() -> None:
    """Python transforms join the chain, so the bound has to count them or a deep chain truncates."""
    attributes = RECOMPUTE_CHAIN_DEPTH_FLOOR + 5

    assert max_recompute_chain_depth(_python_attribute_schema_branch(attributes=attributes)) >= attributes


async def test_chain_self_terminates_on_a_cyclic_schema() -> None:
    """A cyclic schema keeps yielding its peer level by level, but the depth bound stops it.

    Feeding each level's submissions forward as the next level's writes, the cycle alternates between
    the two kinds forever. The bound is the only thing that ends it: below it the peer is always
    dispatched, and at the bound the same input yields nothing.
    """
    schema_branch = _schema_branch(schema=CYCLE_SCHEMA)
    bound = max_recompute_chain_depth(schema_branch)

    written = [WrittenNode(node_id="a-node", kind=CYCLE_A.kind, fields=("summary",))]
    kinds_seen: list[str] = []
    for depth in range(bound):
        submissions, _ = await _submit_next_level(schema_branch=schema_branch, written=written, depth=depth)
        # Below the bound the cyclic peer is always dispatched: the cycle never runs dry on its own.
        assert submissions
        target_kind = submissions[0].target_kind
        kinds_seen.append(target_kind)
        written = [WrittenNode(node_id="next", kind=target_kind, fields=("summary",))]

    # The cycle really did alternate between the two peers, so termination is the bound's doing.
    assert set(kinds_seen) == {CYCLE_A.kind, CYCLE_B.kind}

    submissions, recorder = await _submit_next_level(schema_branch=schema_branch, written=written, depth=bound)
    assert submissions == []
    assert recorder.submit_calls == []


async def test_chain_coalesces_the_next_level_into_one_submission() -> None:
    # The chain schema has level 3's computed summary read level 2's summary across a relationship.
    submissions, recorder = await _submit_next_level(
        schema_branch=_chain_schema_branch(),
        written=[WrittenNode(node_id="l2-node", kind=chain_kind(2), fields=("summary",))],
        depth=0,
    )

    # A single write of level 2's summary chains to exactly one coalesced recompute: level 3's summary.
    computed = recorder.get_submit_calls_for(COMPUTED_ATTRIBUTE_PROCESS_JINJA2)
    assert len(computed) == 1
    assert computed[0]["parameters"]["computed_attribute_kind"] == chain_kind(3)
    assert computed[0]["parameters"]["computed_attribute_name"] == "summary"
    assert computed[0]["parameters"]["object_ids"] == ["l2-node"]
    # The chained level carries the incremented depth so it, in turn, stops at the bound.
    assert computed[0]["parameters"]["recompute_depth"] == 1
    assert [submission.family for submission in submissions] == [COMPUTED_ATTRIBUTE]


async def test_chain_dispatches_nothing_when_no_values_were_written() -> None:
    submissions, recorder = await _submit_next_level(schema_branch=_chain_schema_branch(), written=[], depth=0)

    assert submissions == []
    assert recorder.submit_calls == []


async def test_chain_stops_at_the_depth_bound() -> None:
    schema_branch = _chain_schema_branch()

    # Starting at the bound, the next level would exceed it, so a cyclic schema cannot chain without end.
    submissions, recorder = await _submit_next_level(
        schema_branch=schema_branch,
        written=[WrittenNode(node_id="l2-node", kind=chain_kind(2), fields=("summary",))],
        depth=max_recompute_chain_depth(schema_branch),
    )

    assert submissions == []
    assert recorder.submit_calls == []


async def test_chain_bound_scales_with_the_schema_so_deep_chains_are_not_truncated() -> None:
    """A schema with more targets than the floor raises the bound, so a deep chain is not truncated."""
    schema_branch = _chain_schema_branch(levels=12)
    assert max_recompute_chain_depth(schema_branch) > RECOMPUTE_CHAIN_DEPTH_FLOOR

    # Level 3 reads level 2's summary; at the floor depth the derived bound still dispatches it.
    submissions, _ = await _submit_next_level(
        schema_branch=schema_branch,
        written=[WrittenNode(node_id="l2-node", kind=chain_kind(2), fields=("summary",))],
        depth=RECOMPUTE_CHAIN_DEPTH_FLOOR,
    )

    assert [submission.family for submission in submissions] == [COMPUTED_ATTRIBUTE]
