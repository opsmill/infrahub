from __future__ import annotations

from infrahub.core.constants import RelationshipCardinality
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.diff.merger.exclusion_plan import (
    AttributePropertyPath,
    CardinalityOneDiffResolution,
    MergeExclusionPlan,
    MergeExclusionPlanBuilder,
    RelationshipPath,
)
from infrahub.core.diff.model.path import ConflictSelection, EnrichedDiffNode
from infrahub.core.schema.schema_branch import SchemaBranch
from tests.helpers.diff_factories import (
    EnrichedAttributeFactory,
    EnrichedConflictFactory,
    EnrichedNodeFactory,
    EnrichedPropertyFactory,
    EnrichedRelationshipElementFactory,
    EnrichedRelationshipGroupFactory,
    EnrichedRootFactory,
)

SCHEMA_ATTRIBUTE_UUID = "5c1f6f0e-9a44-4a66-8a0b-0d3c1c7f2a11"
PEER_UUID = "9e7b2f64-3d0a-4f7e-b1b2-6a0e5d4c3b22"
OTHER_PEER_UUID = "1b8d4c2e-7f3a-4e9b-a6c5-2d1e0f9a8b33"
CAR_UUID = "3a6e9d1c-5b2f-4c8d-9e7a-4f0b1c2d3e44"


def _node_with_one_conflict_of_each_resolution(uuid: str, kind: str) -> EnrichedDiffNode:
    """Return a node with an attribute value kept from the base branch and two cardinality-one peers, one from each branch."""
    return EnrichedNodeFactory.build(
        uuid=uuid,
        kind=kind,
        attributes={
            EnrichedAttributeFactory.build(
                name="label",
                properties={
                    EnrichedPropertyFactory.build(
                        property_type=DatabaseEdgeType.HAS_VALUE,
                        conflict=EnrichedConflictFactory.build(
                            selected_branch=ConflictSelection.BASE_BRANCH, resolvable=True
                        ),
                    )
                },
            )
        },
        relationships={
            EnrichedRelationshipGroupFactory.build(
                name="owner",
                identifier="owner__things",
                cardinality=RelationshipCardinality.ONE,
                relationships={
                    EnrichedRelationshipElementFactory.build(
                        peer_id=PEER_UUID,
                        conflict=EnrichedConflictFactory.build(selected_branch=ConflictSelection.DIFF_BRANCH),
                        properties=set(),
                    )
                },
            ),
            EnrichedRelationshipGroupFactory.build(
                name="previous_owner",
                identifier="previous_owner__things",
                cardinality=RelationshipCardinality.ONE,
                relationships={
                    EnrichedRelationshipElementFactory.build(
                        peer_id=OTHER_PEER_UUID,
                        conflict=EnrichedConflictFactory.build(selected_branch=ConflictSelection.BASE_BRANCH),
                        properties=set(),
                    )
                },
            ),
        },
    )


def test_a_node_of_an_excluded_kind_fills_no_list() -> None:
    diff = EnrichedRootFactory.build(
        nodes={
            _node_with_one_conflict_of_each_resolution(uuid=SCHEMA_ATTRIBUTE_UUID, kind="SchemaAttribute"),
            _node_with_one_conflict_of_each_resolution(uuid=CAR_UUID, kind="TestCar"),
        }
    )

    plan = MergeExclusionPlanBuilder().build(
        diff=diff, schema_branch=SchemaBranch(cache={}, name="branch"), excluded_kinds=["SchemaAttribute"]
    )

    assert plan == MergeExclusionPlan(
        excluded_node_uuids=[],
        excluded_attribute_property_paths=[
            AttributePropertyPath(node_uuid=CAR_UUID, attribute_name="label", edge_type="HAS_VALUE")
        ],
        excluded_relationship_paths=[
            RelationshipPath(
                node_uuid=CAR_UUID,
                relationship_identifier="previous_owner__things",
                peer_uuid=OTHER_PEER_UUID,
            )
        ],
        cardinality_one_diff_resolutions=[
            CardinalityOneDiffResolution(
                node_uuid=CAR_UUID,
                relationship_identifier="owner__things",
                selected_peer_uuid=PEER_UUID,
            )
        ],
    )
