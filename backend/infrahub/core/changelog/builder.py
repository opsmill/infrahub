from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.manager import NodeManager

from .diff import DiffChangelogCollector
from .enrichment import NodeLabelLoader, node_label_loader
from .hfid_resolver import ChangelogHfidResolver
from .peer_labels import PeerLabelResolver
from .reciprocal import ReciprocalRelationshipBuilder
from .relationship_getter import RelationshipChangelogGetter
from .secondary_merger import SecondaryChangelogMerger

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import EnrichedDiffRoot
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase


def build_node_label_loader(db: InfrahubDatabase, branch: Branch) -> NodeLabelLoader:
    """Build a label loader that reads the stored labels first and loads nodes only for the rest."""
    return node_label_loader(
        db=db,
        branch=branch,
        schema_branch=db.schema.get_schema_branch(name=branch.name),
        stored_label_loader=NodeManager.get_stored_labels,
        node_loader=NodeManager.get_many,
    )


def build_diff_changelog_collector(
    diff: EnrichedDiffRoot,
    db: InfrahubDatabase,
    branch: Branch,
    excluded_kinds: Sequence[str] = (),
    merge_at: Timestamp | None = None,
    attribute_renames: Mapping[str, Mapping[str, str]] | None = None,
) -> DiffChangelogCollector:
    """Build a changelog collector that reads the schema and the HFIDs on ``branch``, where the events are emitted.

    Args:
        excluded_kinds: Kinds whose diff nodes get no changelog.
        attribute_renames: The name that ``branch`` has for each attribute that the diff names otherwise, by its kind
            and its name in the diff.

    """
    label_loader = build_node_label_loader(db=db, branch=branch)
    return DiffChangelogCollector(
        diff=diff,
        db=db,
        branch=branch,
        hfid_resolver=ChangelogHfidResolver(label_loader=label_loader),
        excluded_kinds=excluded_kinds,
        merge_at=merge_at,
        attribute_renames=attribute_renames,
    )


def build_relationship_changelog_getter(db: InfrahubDatabase, branch: Branch) -> RelationshipChangelogGetter:
    """Build a relationship changelog getter whose peer labels are read from the same database and branch."""
    label_loader = build_node_label_loader(db=db, branch=branch)
    return RelationshipChangelogGetter(
        schema_branch=db.schema.get_schema_branch(name=branch.name),
        peer_label_resolver=PeerLabelResolver(label_loader=label_loader),
        reciprocal_builder=ReciprocalRelationshipBuilder(),
        merger=SecondaryChangelogMerger(),
    )
