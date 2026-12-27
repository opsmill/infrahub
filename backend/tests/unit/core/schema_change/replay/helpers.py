from __future__ import annotations

import weakref
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, override

from infrahub.core.diff.model.path import DataConflictPath
from infrahub.core.schema_change.applier import SchemaChangeApplier
from infrahub.core.schema_change.enums import (
    SchemaChangeSource,
    SchemaOperationNodeType,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import build_schema_replay_planner
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.protocols import BranchDiffReader, RenamedKindNodeChangeReader
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.schema_change.replay.deciders.conflict import MERGE_UNRESOLVED_CONFLICT_ADVICE
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey, SchemaNameLineageBuilder
from infrahub.core.schema_change.replay.planner import StoredSchemaChange
from infrahub.core.schema_change.replay.step_runner import StepRecordStore
from infrahub.core.schema_change.replay.step_schema_saver import StepSchemaUpdateExecutor
from infrahub.core.schema_change.replay.validation_runner import MigrationValidator
from infrahub.core.schema_change.schema_processor import SchemaBranchProcessor
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import DatabaseError
from tests.unit.core.schema_change.helpers import RecordingSchemaChangeApplier

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Sequence

    from pydantic import JsonValue

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import EnrichedDiffConflict, NodeDiffFieldSummary, TrackingId
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.models import SchemaDiff, SchemaUpdateMigrationInfo
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.applier import AppliedSchema, SchemaProcessor
    from infrahub.core.schema_change.enums import SchemaChangeLeftOutReason
    from infrahub.core.schema_change.kind_node_change_repository import KindNodeChanges
    from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineage
    from infrahub.core.schema_change.replay.planner import PlannedStep, SchemaReplayPlan
    from infrahub.core.schema_change.replay.renamed_kind_node_detector import NodeEdgeStatuses
    from infrahub.core.validators.models.validate_migration import (
        SchemaValidateMigrationData,
        SchemaValidatorPathResponseData,
    )

ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
RELATIONSHIPS = SchemaOperationSection.RELATIONSHIPS

MARK_STEP_RUNNING = "mark_step_running"
MARK_STEP_APPLIED = "mark_step_applied"
APPLY_OPERATIONS = "apply_operations"
EXECUTE_SCHEMA_UPDATE = "execute_schema_update"
STEP_RECORD_STORE_ERROR = "Unable to connect to the database"

FIRST_SCHEMA_CHANGE_APPLIED_AT = Timestamp("2026-12-01T09:00:00.000000Z")


def kind_key(kind: str) -> SchemaElementKey:
    return SchemaElementKey(kind=kind, section=None, name=None)


def attribute_key(kind: str, name: str) -> SchemaElementKey:
    return SchemaElementKey(kind=kind, section=ATTRIBUTES, name=name)


def relationship_key(kind: str, name: str) -> SchemaElementKey:
    return SchemaElementKey(kind=kind, section=RELATIONSHIPS, name=name)


def operation_key(operation: SchemaOperation) -> SchemaElementKey:
    """Return the kind or the element that an operation acts on, named as the operation names it."""
    return SchemaElementKey(kind=operation.kind, section=operation.section, name=operation.element_name)


def add_kind(
    *, kind: str, definition: dict[str, JsonValue], node_type: SchemaOperationNodeType = SchemaOperationNodeType.NODE
) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.NODE_ADD, kind=kind, node_type=node_type, value=definition
    )


def remove_kind(*, kind: str) -> SchemaOperation:
    return SchemaOperation(operation_type=SchemaOperationType.NODE_REMOVE, kind=kind)


def rename_kind(*, kind: str, namespace: str, name: str) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.NODE_RENAME, kind=kind, value={"name": name, "namespace": namespace}
    )


def set_kind_property(*, kind: str, property_name: str, value: JsonValue) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.NODE_PROPERTY, kind=kind, property_name=property_name, value=value
    )


def add_element(*, kind: str, section: SchemaOperationSection, definition: dict[str, JsonValue]) -> SchemaOperation:
    name = definition["name"]
    if not isinstance(name, str):
        raise TypeError("The definition of an added element needs a text name")
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_ADD, kind=kind, section=section, element_name=name, value=definition
    )


def remove_element(*, kind: str, section: SchemaOperationSection, name: str) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_REMOVE, kind=kind, section=section, element_name=name
    )


def set_element_property(
    *, kind: str, section: SchemaOperationSection, name: str, property_name: str, value: JsonValue
) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_PROPERTY,
        kind=kind,
        section=section,
        element_name=name,
        property_name=property_name,
        value=value,
    )


def rename_element(*, kind: str, section: SchemaOperationSection, name: str, new_name: str) -> SchemaOperation:
    return set_element_property(kind=kind, section=section, name=name, property_name="name", value=new_name)


def stored_schema_change(
    *, version: int, operations: Sequence[SchemaOperation], source: SchemaChangeSource = SchemaChangeSource.USER
) -> StoredSchemaChange:
    """Return an applied schema change whose ID, summary and time are made from its version."""
    return StoredSchemaChange(
        schema_change_id=f"schema-change-{version}",
        version=version,
        applied_at=FIRST_SCHEMA_CHANGE_APPLIED_AT.add(minutes=version),
        summary=f"schema_change_{version}",
        source=source,
        operations=tuple(operations),
    )


def side_schema_changes(
    operations_by_schema_change: Sequence[Sequence[SchemaOperation]], *, first_version: int
) -> list[StoredSchemaChange]:
    """Return the applied schema changes of one side that hold these operations, in version order from `first_version`."""
    return [
        stored_schema_change(version=version, operations=operations)
        for version, operations in enumerate(operations_by_schema_change, start=first_version)
    ]


DEFAULT_BRANCH_FIRST_VERSION = 1
BRANCH_FIRST_VERSION = 101


def schema_changes_of_both_sides(
    default_branch_changes: Sequence[Sequence[SchemaOperation]], branch_changes: Sequence[Sequence[SchemaOperation]]
) -> tuple[list[StoredSchemaChange], list[StoredSchemaChange]]:
    """Return the applied schema changes of the default branch, numbered from 1, and of the branch, numbered from 101."""
    return (
        side_schema_changes(default_branch_changes, first_version=DEFAULT_BRANCH_FIRST_VERSION),
        side_schema_changes(branch_changes, first_version=BRANCH_FIRST_VERSION),
    )


_SCHEMAS_AFTER_OPERATIONS: weakref.WeakKeyDictionary[SchemaBranch, dict[str, SchemaBranch]] = (
    weakref.WeakKeyDictionary()
)
"""The processed schema after each list of operations, by the schema it was applied to, then by that schema's hash and the operations.

Each entry depends only on its key, and callers receive only a copy of it.
"""


def _schema_after_operations(*, schema: SchemaBranch, operations: Sequence[SchemaOperation]) -> SchemaBranch:
    # Processing the schema is most of the time of these tests, and the same input always gives the same schema.
    key = "\n".join([schema.get_hash(), *(operation.model_dump_json(exclude_unset=True) for operation in operations)])
    schemas_after = _SCHEMAS_AFTER_OPERATIONS.setdefault(schema, {})
    if key not in schemas_after:
        applier = SchemaChangeApplier(processor=SchemaBranchProcessor())
        schemas_after[key] = applier.apply(
            target_schema=schema, operations=operations, default_branch_schema=schema
        ).schema
    return schemas_after[key]


def schema_after(*, schema: SchemaBranch, schema_changes: Sequence[StoredSchemaChange]) -> SchemaBranch:
    """Return a new copy of the schema that a side holds after its schema changes; `schema` is unchanged."""
    for schema_change in schema_changes:
        schema = _schema_after_operations(schema=schema, operations=schema_change.operations)
    return schema.duplicate()


def plan_schema_changes(
    *,
    base_schema: SchemaBranch,
    default_branch_changes: Sequence[StoredSchemaChange],
    branch_changes: Sequence[StoredSchemaChange],
) -> SchemaReplayPlan:
    """Plan the merge of a branch and a default branch that started from `base_schema` and applied these schema changes."""
    return build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan(
        ancestor_schema=base_schema,
        default_branch_schema=schema_after(schema=base_schema, schema_changes=default_branch_changes),
        branch_schema=schema_after(schema=base_schema, schema_changes=branch_changes),
        default_branch_changes=default_branch_changes,
        branch_changes=branch_changes,
        resolutions=SchemaConflictResolutions(),
    )


def plan_two_sides(
    *,
    base_schema: SchemaBranch,
    default_branch_changes: Sequence[Sequence[SchemaOperation]] = (),
    branch_changes: Sequence[Sequence[SchemaOperation]] = (),
) -> SchemaReplayPlan:
    """Plan the merge of a branch and a default branch that started from `base_schema` and made these schema changes."""
    on_default_branch, on_branch = schema_changes_of_both_sides(default_branch_changes, branch_changes)
    return plan_schema_changes(
        base_schema=base_schema, default_branch_changes=on_default_branch, branch_changes=on_branch
    )


@dataclass(frozen=True)
class StepSummary:
    """What a planned step applies, leaves out and refuses, without its schema change and its candidate."""

    operations: list[SchemaOperation] = field(default_factory=list)
    operation_positions: list[int] = field(default_factory=list)
    left_out: list[tuple[int, SchemaChangeLeftOutReason]] = field(default_factory=list)
    """The stored position and the reason of each operation that the step leaves out."""

    refusal: str | None = None
    checked: bool = True


def summarize_steps(steps: Sequence[PlannedStep]) -> list[StepSummary]:
    return [
        StepSummary(
            operations=list(step.operations),
            operation_positions=list(step.operation_positions),
            left_out=[(left_out.position, left_out.reason) for left_out in step.left_out],
            refusal=step.refusal,
            checked=step.checked,
        )
        for step in steps
    ]


def build_lineage(*operations_by_schema_change: Sequence[SchemaOperation]) -> SchemaNameLineage:
    """Return the lineage of one side whose schema changes hold these operations, in version order from 1."""
    return SchemaNameLineageBuilder().build(
        schema_changes=[
            stored_schema_change(version=version, operations=operations)
            for version, operations in enumerate(operations_by_schema_change, start=1)
        ]
    )


@dataclass(frozen=True)
class DiffRequest:
    diff_branch_name: str
    tracking_id: TrackingId


class FakeBranchDiffReader(BranchDiffReader):
    """Returns the conflicts, the field summaries and the created nodes it was built with, and keeps each request."""

    def __init__(
        self,
        *,
        conflicts: Sequence[tuple[str, EnrichedDiffConflict]] = (),
        field_summaries: Sequence[NodeDiffFieldSummary] = (),
        created_node_uuids: Sequence[str] = (),
    ) -> None:
        self.conflicts = list(conflicts)
        self.field_summaries = list(field_summaries)
        self.created_node_uuids = list(created_node_uuids)
        self.conflict_requests: list[DiffRequest] = []
        self.field_summary_requests: list[DiffRequest] = []
        self.created_node_requests: list[DiffRequest] = []
        self.created_node_candidates: list[list[str]] = []

    async def get_all_conflicts_for_diff(
        self, *, diff_branch_name: str, tracking_id: TrackingId
    ) -> AsyncGenerator[tuple[str, EnrichedDiffConflict]]:
        self.conflict_requests.append(DiffRequest(diff_branch_name=diff_branch_name, tracking_id=tracking_id))
        for conflict in self.conflicts:
            yield conflict

    async def get_data_conflicts_for_diff(
        self, *, diff_branch_name: str, tracking_id: TrackingId
    ) -> AsyncGenerator[tuple[DataConflictPath, EnrichedDiffConflict]]:
        async for conflict_path, conflict in self.get_all_conflicts_for_diff(
            diff_branch_name=diff_branch_name, tracking_id=tracking_id
        ):
            data_path = DataConflictPath.parse(conflict_path)
            if data_path is not None:
                yield (data_path, conflict)

    async def get_node_field_summaries(
        self, *, diff_branch_name: str, tracking_id: TrackingId
    ) -> list[NodeDiffFieldSummary]:
        self.field_summary_requests.append(DiffRequest(diff_branch_name=diff_branch_name, tracking_id=tracking_id))
        return list(self.field_summaries)

    async def get_created_node_uuids(
        self, *, diff_branch_name: str, tracking_id: TrackingId, node_ids: Sequence[str]
    ) -> list[str]:
        self.created_node_requests.append(DiffRequest(diff_branch_name=diff_branch_name, tracking_id=tracking_id))
        self.created_node_candidates.append(list(node_ids))
        return [uuid for uuid in self.created_node_uuids if uuid in node_ids]


@dataclass(frozen=True)
class KindNodeChangeRequest:
    changed_on: str
    """`default` for the default branch, or the name of the branch."""

    kinds: tuple[str, ...]
    branched_from: Timestamp
    max_listed: int


class FakeRenamedKindNodeChangeReader(RenamedKindNodeChangeReader):
    """Returns the node changes of each side that it was built with, for the kinds asked for, and keeps each request.

    `requested_edge_statuses` holds the edges that each read of the branch asked for.
    """

    def __init__(
        self,
        *,
        default_branch_changes: Sequence[KindNodeChanges] = (),
        branch_changes: Sequence[KindNodeChanges] = (),
    ) -> None:
        self.default_branch_changes = list(default_branch_changes)
        self.branch_changes = list(branch_changes)
        self.requests: list[KindNodeChangeRequest] = []
        self.requested_edge_statuses: list[NodeEdgeStatuses] = []

    async def get_nodes_changed_on_default_branch(
        self, *, kinds: Sequence[str], branched_from: Timestamp, max_listed: int
    ) -> list[KindNodeChanges]:
        self.requests.append(
            KindNodeChangeRequest(
                changed_on="default", kinds=tuple(kinds), branched_from=branched_from, max_listed=max_listed
            )
        )
        return [change for change in self.default_branch_changes if change.kind in kinds]

    async def get_nodes_changed_on_branch(
        self,
        *,
        kinds: Sequence[str],
        branch: str,
        branched_from: Timestamp,
        edge_statuses: NodeEdgeStatuses,
        max_listed: int,
    ) -> list[KindNodeChanges]:
        self.requested_edge_statuses.append(edge_statuses)
        self.requests.append(
            KindNodeChangeRequest(
                changed_on=branch, kinds=tuple(kinds), branched_from=branched_from, max_listed=max_listed
            )
        )
        return [change for change in self.branch_changes if change.kind in kinds]


class RecordingMigrationValidator(MigrationValidator):
    """Returns the responses it was built with for the constraints it is asked to validate, and keeps each message."""

    def __init__(self, *, responses: Sequence[SchemaValidatorPathResponseData] = ()) -> None:
        self.responses = list(responses)
        self.messages: list[SchemaValidateMigrationData] = []

    async def validate(self, *, message: SchemaValidateMigrationData) -> list[SchemaValidatorPathResponseData]:
        self.messages.append(message)
        requested = {(constraint.constraint_name, constraint.path.get_path()) for constraint in message.constraints}
        return [
            response
            for response in self.responses
            if (response.constraint_name, response.schema_path.get_path()) in requested
        ]


class RecordingStepRecordStore(StepRecordStore):
    """A step record store that keeps each write and appends its name to `order`, which it can share; it stores nothing."""

    def __init__(self, order: list[str], running_stored: bool = True, applied_stored: bool = True) -> None:
        self.order = order
        self.running_stored = running_stored
        """What `mark_step_running` returns."""

        self.applied_stored = applied_stored
        """What `mark_step_applied` returns."""

        self.running_writes: list[tuple[str, Timestamp]] = []
        self.applied_writes: list[str] = []

    @override
    async def mark_step_running(self, *, step_id: str, at: Timestamp) -> bool:
        self.order.append(MARK_STEP_RUNNING)
        self.running_writes.append((step_id, at))
        return self.running_stored

    @override
    async def mark_step_applied(self, *, step_id: str) -> bool:
        self.order.append(MARK_STEP_APPLIED)
        self.applied_writes.append(step_id)
        return self.applied_stored


class FailingStepRecordStore(RecordingStepRecordStore):
    """A step record store that keeps each write, and raises a database error from `mark_step_running`."""

    @override
    async def mark_step_running(self, *, step_id: str, at: Timestamp) -> bool:
        await super().mark_step_running(step_id=step_id, at=at)
        raise DatabaseError(message=STEP_RECORD_STORE_ERROR)


@dataclass(frozen=True)
class StepSchemaUpdate:
    """What one call asked a schema update executor to save and to migrate."""

    branch: Branch
    origin_schema: SchemaBranch
    rollback_schema: SchemaBranch
    candidate_schema: SchemaBranch
    at: Timestamp
    context: InfrahubContext
    diff: SchemaDiff
    migrations: list[SchemaUpdateMigrationInfo]
    limit: list[str]
    user_id: str
    manage_rollback: bool
    step_id: str
    node_scope: MigrationNodeScope
    operation_ats: list[Timestamp]


class RecordingStepSchemaUpdateExecutor(StepSchemaUpdateExecutor):
    """A schema update executor that keeps each call and appends its name to `order`, then raises `error` when it has one.

    It saves no schema and runs no migration, and returns the hash of the candidate schema.
    """

    def __init__(self, order: list[str], error: Exception | None = None) -> None:
        self.order = order
        self.error = error
        self.updates: list[StepSchemaUpdate] = []

    @override
    async def execute(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        rollback_schema: SchemaBranch,
        candidate_schema: SchemaBranch,
        at: Timestamp,
        context: InfrahubContext,
        diff: SchemaDiff,
        migrations: list[SchemaUpdateMigrationInfo],
        limit: list[str],
        user_id: str,
        manage_rollback: bool,
        step_id: str,
        node_scope: MigrationNodeScope,
        operation_ats: Sequence[Timestamp],
    ) -> str:
        self.order.append(EXECUTE_SCHEMA_UPDATE)
        self.updates.append(
            StepSchemaUpdate(
                branch=branch,
                origin_schema=origin_schema,
                rollback_schema=rollback_schema,
                candidate_schema=candidate_schema,
                at=at,
                context=context,
                diff=diff,
                migrations=list(migrations),
                limit=list(limit),
                user_id=user_id,
                manage_rollback=manage_rollback,
                step_id=step_id,
                node_scope=node_scope,
                operation_ats=list(operation_ats),
            )
        )
        if self.error is not None:
            raise self.error
        return candidate_schema.get_hash()


class RegistryWrite(StrEnum):
    BRANCH_SCHEMA = "branch_schema"
    """Give the registry the candidate schema as the schema of the branch."""

    CHANGED_KINDS = "changed_kinds"
    """Write each changed kind into the schema that the registry holds for the branch, in place, as the save of a schema does."""


class RegistryWritingStepSchemaUpdateExecutor(RecordingStepSchemaUpdateExecutor):
    """A schema update executor that keeps each call, then writes the candidate schema to the registry as `write` says.

    It writes nothing to a database and runs no migration. With an error, it raises it and leaves the registry as it is.
    After a write of the changed kinds, it keeps the names of the attributes of each changed kind in the origin schema
    that it was given, which is what a migration of the save reads.
    """

    def __init__(
        self,
        order: list[str],
        schema_manager: SchemaManager,
        write: RegistryWrite = RegistryWrite.BRANCH_SCHEMA,
        error: Exception | None = None,
    ) -> None:
        super().__init__(order=order, error=error)
        self.schema_manager = schema_manager
        self.write = write
        self.origin_attribute_names_after_the_save: list[dict[str, list[str]]] = []
        """For each call that wrote the changed kinds, the attribute names of each changed kind in the origin schema, read after the write."""

    @override
    async def execute(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        rollback_schema: SchemaBranch,
        candidate_schema: SchemaBranch,
        at: Timestamp,
        context: InfrahubContext,
        diff: SchemaDiff,
        migrations: list[SchemaUpdateMigrationInfo],
        limit: list[str],
        user_id: str,
        manage_rollback: bool,
        step_id: str,
        node_scope: MigrationNodeScope,
        operation_ats: Sequence[Timestamp],
    ) -> str:
        schema_hash = await super().execute(
            branch=branch,
            origin_schema=origin_schema,
            rollback_schema=rollback_schema,
            candidate_schema=candidate_schema,
            at=at,
            context=context,
            diff=diff,
            migrations=migrations,
            limit=limit,
            user_id=user_id,
            manage_rollback=manage_rollback,
            step_id=step_id,
            node_scope=node_scope,
            operation_ats=operation_ats,
        )
        if self.write is RegistryWrite.BRANCH_SCHEMA:
            self.schema_manager.set_schema_branch(name=branch.name, schema=candidate_schema)
            return schema_hash
        for kind in diff.changed:
            self.schema_manager.set(
                name=kind, schema=candidate_schema.get(name=kind, duplicate=False), branch=branch.name
            )
        self.origin_attribute_names_after_the_save.append(
            {kind: origin_schema.get(name=kind, duplicate=False).attribute_names for kind in diff.changed}
        )
        return schema_hash


class OrderRecordingSchemaChangeApplier(RecordingSchemaChangeApplier):
    """An applier that records each call and appends its name to `order`, which it can share, then applies the operations."""

    def __init__(self, processor: SchemaProcessor, order: list[str]) -> None:
        super().__init__(processor=processor)
        self.order = order

    @override
    def apply(
        self,
        *,
        target_schema: SchemaBranch,
        operations: Sequence[SchemaOperation],
        default_branch_schema: SchemaBranch,
    ) -> AppliedSchema:
        self.order.append(APPLY_OPERATIONS)
        return super().apply(
            target_schema=target_schema, operations=operations, default_branch_schema=default_branch_schema
        )
