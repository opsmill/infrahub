"""Schema loads on a small base schema, and the state of a branch whose loads are stored from a given time only."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, override
from uuid import NAMESPACE_OID, uuid5

from infrahub.core.branch import Branch
from infrahub.core.merge.schema_plan_builder import (
    MergeRegistrySchemaReader,
    MergeSchemaPlanBuilder,
    StoredSchemaChangeReader,
    StoredSchemaChangesReader,
)
from infrahub.core.rebase.refusals import REBASE_UNRESOLVED_CONFLICT_ADVICE
from infrahub.core.rebase.upgrade_schema_changes import UpgradeSchemaChangesReader
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.cleared_fields import SchemaFieldClears
from infrahub.core.schema_change.difference_builder import SchemaDifferenceOperationBuilder
from infrahub.core.schema_change.enums import SchemaChangeSource
from infrahub.core.schema_change.factory import build_schema_candidate_builder, build_schema_replay_planner
from infrahub.core.schema_change.operation_builder import SchemaOperationBuilder
from infrahub.core.schema_change.operations import build_schema_change_summary
from infrahub.core.schema_change.protocols import StoredSchemaReader
from infrahub.core.schema_change.replay.planner import StoredSchemaChange
from infrahub.core.schema_change.repository import AppliedSchemaChanges
from infrahub.core.schema_change.schema_processor import SavedSchemaProcessor
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import SchemaNotFoundError
from tests.unit.core.merge.helpers import FixedMergeSchemaSource
from tests.unit.core.schema_change.before_merge.helpers import RecordingSelectionReader
from tests.unit.core.schema_change.helpers import build_processed_schema

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.repository import AppliedSchemaChangeRange

MAIN = "main"
FEATURE = "feature"
RECORDS_GRAPH_VERSION = 85
BRANCHED_FROM = Timestamp("2026-12-01T08:00:00.000000Z")
UPGRADED_AT = Timestamp("2026-12-02T08:00:00.000000Z")
REBASED_AT = Timestamp("2026-12-03T08:00:00.000000Z")

SchemaFile = dict[str, Any]
type Load = Callable[[SchemaBranch], SchemaFile]
"""Builds the schema file of a load from the schema that the file is loaded on, which holds the IDs that a rename states."""


class LoadRefusedError(Exception):
    """A schema file cannot be loaded, or changes nothing."""


@dataclass(frozen=True)
class BranchState:
    """The schemas that a branch had, and the schema changes that gave them."""

    name: str
    schemas: tuple[tuple[Timestamp, SchemaBranch], ...]
    """Each schema with the time from which the branch holds it, in the order of time."""

    schema_changes: tuple[StoredSchemaChange, ...] = field(default=())

    @property
    def schema(self) -> SchemaBranch:
        return self.schemas[-1][1]

    def schema_at(self, at: Timestamp) -> SchemaBranch:
        return [schema for held_from, schema in self.schemas if held_from <= at][-1]

    def load(self, load: Load, *, at: Timestamp, source: SchemaChangeSource = SchemaChangeSource.USER) -> BranchState:
        """Return the state after the load of a schema file at `at`.

        Raises:
            LoadRefusedError: When the schema of the branch refuses the file, or the file changes nothing.

        """
        schema_root = SchemaRoot.model_validate(load(self.schema))
        try:
            candidate = build_schema_candidate_builder().from_schema_root(
                branch_schema=self.schema,
                schema_root=schema_root,
                default_branch_schema=self.schema,
                enforce_update_support=source is SchemaChangeSource.USER,
                clears=SchemaFieldClears(),
            )
        except (ValueError, SchemaNotFoundError) as exc:
            raise LoadRefusedError(str(exc)) from exc
        if candidate.validation.errors:
            raise LoadRefusedError("; ".join(error.to_string() for error in candidate.validation.errors))
        if not candidate.operations:
            raise LoadRefusedError("The schema file changes nothing")
        version = len(self.schema_changes) + 1
        schema_change = StoredSchemaChange(
            schema_change_id=f"{self.name}-{version}",
            version=version,
            applied_at=at,
            summary=build_schema_change_summary(operations=candidate.operations),
            source=source,
            operations=tuple(candidate.operations),
        )
        schema = _as_stored(schema=candidate.schema, id_prefix=schema_change.schema_change_id)
        return replace(
            self, schemas=(*self.schemas, (at, schema)), schema_changes=(*self.schema_changes, schema_change)
        )


def _as_stored(*, schema: SchemaBranch, id_prefix: str) -> SchemaBranch:
    """Return the schema as the database gives it back: without the removed kinds, and with an ID on each kind and defined element.

    An attribute or a relationship that a kind inherits has no ID.
    """
    stored = schema.duplicate()
    SavedSchemaProcessor().process(schema=stored, default_branch_schema=stored)
    for kind in stored.node_and_generic_names:
        node = stored.get(name=kind)
        for item, name in [
            (node, ""),
            *((element, element.name) for element in (*node.attributes, *node.relationships) if not element.inherited),
        ]:
            if item.id is None:
                item.id = str(uuid5(NAMESPACE_OID, f"{id_prefix}.{kind}.{name}"))
        stored.set(name=kind, schema=node)
    return stored


class _SchemaHistoryReader(StoredSchemaReader):
    """Returns the schema that a branch held at the time asked for, or raises for a schema that this version does not accept."""

    def __init__(
        self, states: Mapping[str, BranchState], unaccepted: Mapping[tuple[str, Timestamp], Exception] | None = None
    ) -> None:
        """Build the reader.

        Args:
            unaccepted: What reading the schema of a branch at a time raises.

        """
        self.states = states
        self.unaccepted = unaccepted or {}

    @override
    async def load_schema(self, *, branch: Branch, at: Timestamp | None = None) -> SchemaBranch:
        state = self.states[branch.name]
        if at is None:
            return state.schema
        if error := self.unaccepted.get((branch.name, at)):
            raise error
        return state.schema_at(at)


class _SchemaChangesSince(StoredSchemaChangeReader):
    """Returns the schema changes that each branch applied from `stored_from` on, inside the range asked for."""

    def __init__(self, states: Mapping[str, BranchState], stored_from: Timestamp) -> None:
        self.states = states
        self.stored_from = stored_from

    @override
    async def list_applied_schema_changes(
        self, *, ranges: Sequence[AppliedSchemaChangeRange]
    ) -> dict[str, AppliedSchemaChanges]:
        return {applied_range.branch: self._read(applied_range=applied_range) for applied_range in ranges}

    def _read(self, *, applied_range: AppliedSchemaChangeRange) -> AppliedSchemaChanges:
        stored = [
            schema_change
            for schema_change in self.states[applied_range.branch].schema_changes
            if schema_change.applied_at >= self.stored_from
        ]
        highest_version = stored[-1].version if stored else None
        return AppliedSchemaChanges(
            schema_changes=tuple(
                schema_change
                for schema_change in stored
                if applied_range.applied_after is None or schema_change.applied_at > applied_range.applied_after
            ),
            highest_version=highest_version,
            highest_version_at_or_before=highest_version,
        )


def build_changes_reader(
    *,
    states: Mapping[str, BranchState],
    stored_from: Timestamp,
    unaccepted: Mapping[tuple[str, Timestamp], Exception] | None = None,
) -> UpgradeSchemaChangesReader:
    return UpgradeSchemaChangesReader(
        stored_schema_changes_reader=StoredSchemaChangesReader(
            records=_SchemaChangesSince(states=states, stored_from=stored_from)
        ),
        schema_reader=_SchemaHistoryReader(states=states, unaccepted=unaccepted),
        difference_builder=SchemaDifferenceOperationBuilder(operation_builder=SchemaOperationBuilder()),
        records_graph_version=RECORDS_GRAPH_VERSION,
    )


def feature_branch(*, graph_version: int | None, branched_from: Timestamp = BRANCHED_FROM) -> Branch:
    return Branch(name=FEATURE, branched_from=branched_from.to_string(), graph_version=graph_version)


async def plan_rebase(
    *,
    default_branch: BranchState,
    branch: BranchState,
    stored_from: Timestamp,
    graph_version: int | None,
    branched_from: Timestamp = BRANCHED_FROM,
) -> MergeSchemaPlan:
    """Plan the rebase of a branch when only the schema changes applied from `stored_from` on are stored."""
    states = {MAIN: default_branch, FEATURE: branch}
    builder = MergeSchemaPlanBuilder(
        current_schemas=MergeRegistrySchemaReader(
            schema_source=FixedMergeSchemaSource({name: state.schema for name, state in states.items()})
        ),
        schema_reader=_SchemaHistoryReader(states=states),
        schema_changes_reader=build_changes_reader(states=states, stored_from=stored_from),
        selection_reader=RecordingSelectionReader(),
        planner=build_schema_replay_planner(unresolved_conflict_advice=REBASE_UNRESOLVED_CONFLICT_ADVICE),
    )
    return await builder.build(
        branch=feature_branch(graph_version=graph_version, branched_from=branched_from),
        default_branch=Branch(name=MAIN),
        at=REBASED_AT,
    )


TEXT: dict[str, Any] = {"kind": "Text", "optional": True}
DEVICE = "TestingDevice"
CRATE = "TestingCrate"
CHOICES = [{"name": "active"}, {"name": "reserved"}]

WITHOUT_PROFILE = {"generate_profile": False}
"""Keeps the schema small, because processing a schema takes most of the time of a plan."""

BASE_SCHEMA_FILE: SchemaFile = {
    "generics": [
        {"name": "Asset", "namespace": "Testing", **WITHOUT_PROFILE, "attributes": [{"name": "serial", **TEXT}]},
        {"name": "Owned", "namespace": "Testing", **WITHOUT_PROFILE, "attributes": [{"name": "owner", **TEXT}]},
    ],
    "nodes": [
        {
            "name": "Device",
            "namespace": "Testing",
            **WITHOUT_PROFILE,
            "inherit_from": ["TestingAsset"],
            "human_friendly_id": ["name__value", "color__value"],
            "order_by": ["color__value"],
            "attributes": [
                {"name": "name", "kind": "Text"},
                {"name": "color", **TEXT, "unique": True},
                {"name": "finish", **TEXT},
                {"name": "status", "kind": "Dropdown", "optional": True, "choices": CHOICES},
            ],
            "relationships": [
                {"name": "tags", "peer": "TestingTag", "cardinality": "many", "optional": True},
                {
                    "name": "spares",
                    "peer": "TestingTag",
                    "cardinality": "many",
                    "optional": True,
                    "identifier": "device__spares",
                },
            ],
        },
        {"name": "Tag", "namespace": "Testing", **WITHOUT_PROFILE, "attributes": [{"name": "name", "kind": "Text"}]},
        {"name": "Crate", "namespace": "Testing", **WITHOUT_PROFILE, "attributes": [{"name": "name", "kind": "Text"}]},
        {"name": "Pallet", "namespace": "Testing", **WITHOUT_PROFILE, "attributes": [{"name": "name", "kind": "Text"}]},
    ],
}


def build_base_schema(schema_file: SchemaFile = BASE_SCHEMA_FILE) -> SchemaBranch:
    schema = build_processed_schema([SchemaRoot.model_validate(schema_file)])
    return _as_stored(schema=schema, id_prefix="base")


def branch_state(*, name: str, schema: SchemaBranch) -> BranchState:
    return BranchState(name=name, schemas=((BRANCHED_FROM, schema),))
