from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, assert_never

from infrahub.core.constants import (
    SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD,
    SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE,
    SCHEMA_UPDATE_NODE_INHERIT_FROM_UPDATE,
    SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE,
    SchemaPathType,
)
from infrahub.core.migrations import MIGRATION_MAP
from infrahub.core.migrations.schema.attribute_name_update import AttributeNameUpdateMigration
from infrahub.core.migrations.schema.node_kind_update import NodeKindUpdateMigration
from infrahub.core.migrations.schema.node_remove import NodeRemoveMigration
from infrahub.core.migrations.schema.scheduler import migration_sort_key
from infrahub.core.migrations.shared import SchemaMigration
from infrahub.core.schema import GenericSchema, NodeSchema
from infrahub.core.schema_change.enums import SchemaChangeMigrationCountUnknownReason

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.migrations.schema.scheduler import MigrationSortKey
    from infrahub.core.models import SchemaUpdateMigrationInfo
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.schema.schema_branch import SchemaBranch


@dataclass(frozen=True)
class _KindWrite:
    """A migration that changes which nodes of some kinds a later migration selects."""

    sort_key: MigrationSortKey
    reason: SchemaChangeMigrationCountUnknownReason
    kinds: frozenset[str]
    """A migration of a later phase on one of these kinds selects other nodes once this migration has run."""

    peer_kinds: frozenset[str] = frozenset()
    """A later relationship removal whose peer is one of these kinds deletes fewer peers once this migration has run."""

    same_phase_kinds: frozenset[str] = frozenset()
    """A migration of the same phase on one of these kinds that runs after this one selects other nodes."""


@dataclass(frozen=True)
class _AttributeRename:
    """An attribute rename, after which a later migration selects the attribute by its new name."""

    sort_key: MigrationSortKey
    kind: str
    field_name: str
    previous_name: str | None
    """A later migration on this name selects nodes whose attribute of that name the rename has moved away."""


type _EarlierWrite = _KindWrite | _AttributeRename


@dataclass
class MigrationCountHistory:
    """Selections changed by completed steps of one direction, in the order the merge applies them."""

    writes: list[_EarlierWrite] = field(default_factory=list)
    added_or_removed: set[tuple[str, str]] = field(default_factory=set)


class MigrationCountDependencyDetector:
    """Finds the migrations of a schema update that select nodes by what a migration that runs before them writes.

    Every migration is counted on the graph before any migration of the update runs, so the count of such a
    migration is not what applying the update would change. A migration that is alone on its kind and its
    attribute is counted as the update would run it.
    """

    def detect(
        self,
        *,
        migrations: Sequence[SchemaUpdateMigrationInfo],
        previous_schema: SchemaBranch,
        new_schema: SchemaBranch,
        history: MigrationCountHistory | None = None,
    ) -> list[SchemaChangeMigrationCountUnknownReason | None]:
        """Return, for each migration in the order given, why its count is not known, or `None` when it is.

        Args:
            previous_schema: The schema of the branch before the update.
            new_schema: The schema of the branch after the update.
            history: Earlier writes in this direction. The current step is added after its counts are classified.

        """
        writes = sorted(
            (
                write
                for migration in migrations
                if (
                    write := self._earlier_write(
                        migration=migration, previous_schema=previous_schema, new_schema=new_schema
                    )
                )
                is not None
            ),
            key=lambda write: write.sort_key,
        )
        reasons = [
            self._reason(
                migration=migration,
                writes=writes,
                previous_schema=previous_schema,
                new_schema=new_schema,
                history=history,
            )
            for migration in migrations
        ]
        if history is not None:
            history.writes.extend(writes)
            history.added_or_removed.update(
                (migration.path.schema_kind, migration.path.field_name)
                for migration in migrations
                if migration.migration_name in {SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD, SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE}
                and migration.path.field_name is not None
            )
        return reasons

    def _earlier_write(
        self, migration: SchemaUpdateMigrationInfo, previous_schema: SchemaBranch, new_schema: SchemaBranch
    ) -> _EarlierWrite | None:
        migration_class = MIGRATION_MAP.get(migration.migration_name)
        if migration_class is None:
            return None
        sort_key = migration_sort_key(migration=migration, migration_class=migration_class)
        path = migration.path
        previous_node = SchemaMigration.get_previous_node_schema(
            schema_path=path, previous_schema=previous_schema, new_schema=new_schema
        )
        if migration_class is AttributeNameUpdateMigration and path.field_name is not None:
            return _AttributeRename(
                sort_key=sort_key,
                kind=path.schema_kind,
                field_name=path.field_name,
                previous_name=_previous_attribute_name(
                    previous_node=previous_node,
                    new_node=new_schema.get(name=path.schema_kind, duplicate=False),
                    field_name=path.field_name,
                ),
            )
        if migration_class is NodeKindUpdateMigration:
            previous_generics = _generics(previous_node)
            new_generics = _generics(new_schema.get(name=path.schema_kind, duplicate=False))
            if migration.migration_name == SCHEMA_UPDATE_NODE_INHERIT_FROM_UPDATE:
                return _KindWrite(
                    sort_key=sort_key,
                    reason=SchemaChangeMigrationCountUnknownReason.INHERITANCE_CHANGED,
                    kinds=previous_generics ^ new_generics,
                    same_phase_kinds=frozenset({path.schema_kind}),
                )
            # The profiles and templates that a migration on a generic selects come from the kinds that use it.
            return _KindWrite(
                sort_key=sort_key,
                reason=SchemaChangeMigrationCountUnknownReason.KIND_RENAMED,
                kinds=frozenset({path.schema_kind}) | previous_generics | new_generics,
                same_phase_kinds=frozenset({path.schema_kind}),
            )
        if migration_class is NodeRemoveMigration:
            removed = frozenset({path.schema_kind}) | _generics(previous_node)
            # The removal of a generic selects the nodes of the kinds that use it, by the label of the generic.
            return _KindWrite(
                sort_key=sort_key,
                reason=SchemaChangeMigrationCountUnknownReason.KIND_REMOVED,
                kinds=removed,
                peer_kinds=removed,
                same_phase_kinds=removed | _users(previous_node),
            )
        return None

    def _reason(
        self,
        migration: SchemaUpdateMigrationInfo,
        writes: Sequence[_EarlierWrite],
        history: MigrationCountHistory | None,
        previous_schema: SchemaBranch,
        new_schema: SchemaBranch,
    ) -> SchemaChangeMigrationCountUnknownReason | None:
        migration_class = MIGRATION_MAP.get(migration.migration_name)
        if migration_class is None:
            return None
        sort_key = migration_sort_key(migration=migration, migration_class=migration_class)
        path = migration.path
        peer = self._removed_relationship_peer(
            migration=migration, previous_schema=previous_schema, new_schema=new_schema
        )
        if history is not None and (history.writes or history.added_or_removed):
            reason = self._earlier_step_reason(
                history=history, migration=migration, previous_schema=previous_schema, new_schema=new_schema, peer=peer
            )
            if reason is not None:
                return reason
        for write in writes:
            if write.sort_key >= sort_key:
                break
            later_phase = write.sort_key.phase_rank < sort_key.phase_rank
            match write:
                case _KindWrite():
                    if not later_phase:
                        if path.schema_kind in write.same_phase_kinds:
                            return write.reason
                    elif path.schema_kind in write.kinds or (peer is not None and peer in write.peer_kinds):
                        return write.reason
                case _AttributeRename():
                    if (
                        later_phase
                        and write.kind == path.schema_kind
                        and (
                            path.path_type == SchemaPathType.NODE
                            or path.field_name == write.field_name
                            or (write.previous_name is not None and path.field_name == write.previous_name)
                        )
                    ):
                        return SchemaChangeMigrationCountUnknownReason.ATTRIBUTE_RENAMED
                case _:
                    assert_never(write)
        return None

    def _earlier_step_reason(
        self,
        *,
        history: MigrationCountHistory,
        migration: SchemaUpdateMigrationInfo,
        previous_schema: SchemaBranch,
        new_schema: SchemaBranch,
        peer: str | None,
    ) -> SchemaChangeMigrationCountUnknownReason | None:
        # A rename reads the old name, which can itself be the result of a rename in an earlier step.
        path = migration.path
        migration_class = MIGRATION_MAP.get(migration.migration_name)
        kind = path.schema_kind
        name = path.field_name
        if migration_class in {NodeKindUpdateMigration, AttributeNameUpdateMigration}:
            previous_node = SchemaMigration.get_previous_node_schema(
                schema_path=path, previous_schema=previous_schema, new_schema=new_schema
            )
            if previous_node is not None:
                kind = previous_node.kind
            if migration_class is AttributeNameUpdateMigration and name is not None:
                name = _previous_attribute_name(
                    previous_node=previous_node,
                    new_node=new_schema.get(name=path.schema_kind, duplicate=False),
                    field_name=name,
                )
        if path.path_type is SchemaPathType.ATTRIBUTE and name is not None and (kind, name) in history.added_or_removed:
            return SchemaChangeMigrationCountUnknownReason.ATTRIBUTE_ADDED_OR_REMOVED
        for write in history.writes:
            if isinstance(write, _KindWrite):
                if kind in write.kinds or (peer is not None and peer in write.peer_kinds):
                    return write.reason
                if migration_class in {NodeKindUpdateMigration, NodeRemoveMigration} and kind in write.same_phase_kinds:
                    return write.reason
            elif write.kind == kind and (
                path.path_type is SchemaPathType.NODE
                or (name is not None and name in {write.field_name, write.previous_name})
            ):
                return SchemaChangeMigrationCountUnknownReason.ATTRIBUTE_RENAMED
        return None

    def _removed_relationship_peer(
        self, migration: SchemaUpdateMigrationInfo, previous_schema: SchemaBranch, new_schema: SchemaBranch
    ) -> str | None:
        if migration.migration_name != SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE or migration.path.field_name is None:
            return None
        previous_node = SchemaMigration.get_previous_node_schema(
            schema_path=migration.path, previous_schema=previous_schema, new_schema=new_schema
        )
        if previous_node is None:
            return None
        relationship = previous_node.get_relationship_or_none(name=migration.path.field_name)
        return relationship.peer if relationship is not None else None


def _previous_attribute_name(
    previous_node: MainSchemaTypes | None, new_node: MainSchemaTypes, field_name: str
) -> str | None:
    new_attribute = new_node.get_attribute_or_none(name=field_name)
    if previous_node is None or new_attribute is None:
        return None
    # An inherited attribute holds no ID of its own, only the ID of the attribute of its generic.
    attribute_id = new_attribute.id or new_attribute.source_attribute_id
    if attribute_id is None:
        return None
    for attribute in previous_node.attributes:
        if attribute.id == attribute_id or (attribute.inherited and attribute.source_attribute_id == attribute_id):
            return attribute.name
    return None


def _generics(node: MainSchemaTypes | None) -> frozenset[str]:
    if isinstance(node, NodeSchema):
        return frozenset(node.inherit_from)
    return frozenset()


def _users(node: MainSchemaTypes | None) -> frozenset[str]:
    if isinstance(node, GenericSchema):
        return frozenset(node.used_by)
    return frozenset()
