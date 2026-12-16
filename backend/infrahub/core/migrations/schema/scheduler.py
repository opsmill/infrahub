from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from infrahub.core.migrations.schema.phases import MIGRATION_PHASE_RANKS, MigrationPhase

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.migrations.shared import SchemaMigration
    from infrahub.core.models import SchemaUpdateMigrationInfo
    from infrahub.core.schema.schema_branch import SchemaBranch


class MigrationSortKey(NamedTuple):
    """Orders the migrations of one schema application in the order they run, compared field by field."""

    phase_rank: int
    schema_kind: str
    field_name: str
    property_name: str
    path_type: str
    migration_name: str


def migration_sort_key(
    migration: SchemaUpdateMigrationInfo, migration_class: type[SchemaMigration]
) -> MigrationSortKey:
    """Return the key that orders the migrations of one schema application in the order they run."""
    path = migration.path
    return MigrationSortKey(
        phase_rank=MIGRATION_PHASE_RANKS[migration_class.phase],
        schema_kind=path.schema_kind,
        field_name=path.field_name or "",
        property_name=path.property_name or "",
        path_type=path.path_type.value,
        migration_name=migration.migration_name,
    )


@dataclass(frozen=True)
class PositionedMigration:
    position: int
    """The index of the migration in the migrations of the schema application, in the order in which they run."""
    migration: SchemaUpdateMigrationInfo


@dataclass(frozen=True)
class ScheduledPhase:
    phase: MigrationPhase
    groups: tuple[tuple[PositionedMigration, ...], ...]
    """Groups run at the same time, and the migrations of a group run one after another."""


@dataclass(frozen=True)
class MigrationSchedule:
    migrations: tuple[PositionedMigration, ...]
    phases: tuple[ScheduledPhase, ...]


@dataclass(frozen=True)
class _ClassifiedMigration:
    migration: SchemaUpdateMigrationInfo
    migration_class: type[SchemaMigration]

    @property
    def sort_key(self) -> MigrationSortKey:
        return migration_sort_key(migration=self.migration, migration_class=self.migration_class)


class MigrationScheduler:
    """Decide the order in which the migrations of one schema application run."""

    def __init__(self, migration_classes: Mapping[str, type[SchemaMigration] | None]) -> None:
        self.migration_classes = migration_classes

    def schedule(
        self,
        migrations: Sequence[SchemaUpdateMigrationInfo],
        previous_schema: SchemaBranch,
        new_schema: SchemaBranch,
    ) -> MigrationSchedule:
        """Split the migrations into phases and each phase into groups, and keep the order in which they come.

        It expects the migrations in the order that `order` gives: the position of each migration is its index in
        `migrations`, which is the position of its record.

        Raises:
            ValueError: When a migration name has no migration class.

        """
        classified = [self._classify(migration=migration) for migration in migrations]
        positioned = self._positioned(classified=classified)

        phases: list[ScheduledPhase] = []
        for phase in MigrationPhase:
            members = [
                (item, positioned_migration)
                for item, positioned_migration in zip(classified, positioned, strict=True)
                if item.migration_class.phase == phase
            ]
            if not members:
                continue
            groups: tuple[tuple[PositionedMigration, ...], ...]
            if phase == MigrationPhase.KIND_UPDATE:
                # concurrent duplications of overlapping vertices can each create a replacement vertex
                groups = (tuple(positioned_migration for _, positioned_migration in members),)
            else:
                groups = self._group(members=members, previous_schema=previous_schema, new_schema=new_schema)
            phases.append(ScheduledPhase(phase=phase, groups=groups))

        return MigrationSchedule(migrations=positioned, phases=tuple(phases))

    def order(self, migrations: Sequence[SchemaUpdateMigrationInfo]) -> tuple[PositionedMigration, ...]:
        """Sort the migrations by phase, then by schema path, then by migration name, and give each one its position.

        The migrations come in the order of a set, so the sort keeps the positions the same between two runs of a load.

        Raises:
            ValueError: When a migration name has no migration class.

        """
        classified = sorted((self._classify(migration=migration) for migration in migrations), key=lambda c: c.sort_key)
        return self._positioned(classified=classified)

    @staticmethod
    def _positioned(classified: Sequence[_ClassifiedMigration]) -> tuple[PositionedMigration, ...]:
        return tuple(
            PositionedMigration(position=position, migration=item.migration) for position, item in enumerate(classified)
        )

    def _classify(self, migration: SchemaUpdateMigrationInfo) -> _ClassifiedMigration:
        migration_class = self.migration_classes.get(migration.migration_name)
        if migration_class is None:
            raise ValueError(f"No migration class for {migration.migration_name!r} on {migration.path.get_path()!r}")
        return _ClassifiedMigration(migration=migration, migration_class=migration_class)

    @staticmethod
    def _group(
        members: Sequence[tuple[_ClassifiedMigration, PositionedMigration]],
        previous_schema: SchemaBranch,
        new_schema: SchemaBranch,
    ) -> tuple[tuple[PositionedMigration, ...], ...]:
        """Put migrations whose changed kinds overlap, directly or through other migrations, in one group."""
        groups: list[tuple[set[str], list[PositionedMigration]]] = []
        for item, positioned_migration in members:
            changed_kinds = set(
                item.migration_class.get_changed_kinds(
                    schema_path=item.migration.path, previous_schema=previous_schema, new_schema=new_schema
                )
            )
            overlapping = [group for group in groups if group[0] & changed_kinds]
            merged_kinds = changed_kinds.union(*(kinds for kinds, _ in overlapping))
            merged_members = sorted(
                [positioned_migration, *(member for _, group_members in overlapping for member in group_members)],
                key=lambda member: member.position,
            )
            groups = [group for group in groups if not group[0] & changed_kinds]
            groups.append((merged_kinds, merged_members))

        ordered = sorted(groups, key=lambda group: group[1][0].position)
        return tuple(tuple(group_members) for _, group_members in ordered)
