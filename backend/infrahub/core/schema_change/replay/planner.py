from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaChangeStepDirection
from infrahub.core.schema_change.replay.side_replay import Decisions

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.path import SchemaPath
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.core.schema_change.enums import SchemaChangeLeftOutReason
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
    from infrahub.core.schema_change.replay.deciders.decider import Decider
    from infrahub.core.schema_change.replay.side_reader import SchemaReplaySideReader
    from infrahub.core.schema_change.replay.step_builder import SchemaReplayStepBuilder
    from infrahub.core.timestamp import Timestamp

SOURCES_ACCEPTING_PROPERTIES_WITHOUT_MIGRATION = frozenset(
    {SchemaChangeSource.CORE_SCHEMA_UPDATE, SchemaChangeSource.UPGRADE}
)
"""The sources whose schema change can hold an update of the core schema, which changes properties that have no migration."""


@dataclass(frozen=True)
class StoredSchemaChange:
    """An applied schema change of one branch, with its operations in their stored order."""

    schema_change_id: str
    version: int | None
    """None for a schema change that was built from the difference between two schemas and is not stored yet."""

    applied_at: Timestamp
    """The time from which the schema of its branch holds it; the time of the calculation for a staged one."""

    summary: str
    source: SchemaChangeSource
    operations: tuple[SchemaOperation, ...]

    @property
    def accepts_properties_without_migration(self) -> bool:
        """Whether the schema change can change a property that has no migration, which refuses one of any other source."""
        return self.source in SOURCES_ACCEPTING_PROPERTIES_WITHOUT_MIGRATION


@dataclass(frozen=True)
class LeftOutOperation:
    """An operation of a schema change that a step does not apply."""

    position: int
    """The stored position of the operation in its schema change."""

    operation: SchemaOperation
    """Named as its schema change stores it."""

    reason: SchemaChangeLeftOutReason


@dataclass(frozen=True)
class PlannedStep:
    """What applying one schema change of a side to the schema of the other side does.

    Raises:
        ValueError: When the step holds a candidate together with a refusal, a candidate while it is not checked, or
            a candidate without the schema that it starts from.

    """

    direction: SchemaChangeStepDirection
    schema_change: StoredSchemaChange
    operations: tuple[SchemaOperation, ...]
    """The operations to apply, in the names of the schema that the step is applied to."""

    operation_positions: tuple[int, ...]
    """The stored position, in the schema change, of each operation of `operations`."""

    left_out: tuple[LeftOutOperation, ...]
    origin_schema: SchemaBranch | None
    """The schema that the step starts from, which no registry holds; `None` for a step that is not checked."""

    candidate: SchemaCandidate | None
    """The schema after the step, whose causes name stored positions; `None` for a refused step and one not checked."""

    last_schema: SchemaBranch | None
    """The schema after the last step of the same direction; `None` when a step of that direction is refused."""

    replaced_constraints: frozenset[SchemaPath]
    """The path of each constraint of `candidate` that a later step of the same direction replaces."""

    refusal: str | None
    """Why the step cannot be applied."""

    checked: bool
    """False for a step after a refused step, whose schema cannot be built."""

    saves_schema: bool
    """Whether running the step saves the schema of `candidate`, or runs its migrations only."""

    def __post_init__(self) -> None:
        if self.candidate is not None and self.refusal is not None:
            raise ValueError("A planned step with a refusal holds no candidate")
        if self.candidate is not None and not self.checked:
            raise ValueError("A planned step that is not checked holds no candidate")
        if self.candidate is not None and self.origin_schema is None:
            raise ValueError("A planned step with a candidate holds the schema that it starts from")


@dataclass(frozen=True)
class SchemaReplayPlan:
    """The steps that a merge applies to each side, in the order of each direction."""

    default_on_branch: tuple[PlannedStep, ...]
    """The schema changes of the default branch, applied to the schema of the branch."""

    branch_on_default: tuple[PlannedStep, ...]
    """The schema changes of the branch, applied to the schema of the default branch."""

    final_schema: SchemaBranch | None
    """The schema of the default branch after its last step; `None` when a step of either direction is refused."""

    @property
    def refusals(self) -> list[PlannedStep]:
        """The refused steps, those applied to the branch first."""
        return [step for step in (*self.default_on_branch, *self.branch_on_default) if step.refusal is not None]


class SchemaReplayPlanner:
    """Plans the steps that apply the schema changes of one side to the schema of the other side, in memory.

    The deciders run in their order, and a decision of an earlier decider wins over a later one on the same operation
    or schema change.
    """

    def __init__(
        self,
        side_reader: SchemaReplaySideReader,
        deciders: list[Decider],
        step_builder: SchemaReplayStepBuilder,
    ) -> None:
        self.side_reader = side_reader
        self.deciders = deciders
        self.step_builder = step_builder

    def plan(
        self,
        *,
        ancestor_schema: SchemaBranch,
        default_branch_schema: SchemaBranch,
        branch_schema: SchemaBranch,
        default_branch_changes: Sequence[StoredSchemaChange],
        branch_changes: Sequence[StoredSchemaChange],
        resolutions: SchemaConflictResolutions,
    ) -> SchemaReplayPlan:
        """Plan both directions of a merge; no schema that it receives is changed.

        Args:
            ancestor_schema: The schema of the default branch when the branch was created or last rebased.
            default_branch_changes: The schema changes that the default branch applied after that moment, in the order
                in which it applied them.
            branch_changes: The schema changes that the branch applied, in the order in which it applied them.

        """
        default_on_branch = self.plan_direction(
            direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
            saves_schema=False,
            base_schema=ancestor_schema,
            target_schema=branch_schema,
            target_changes=branch_changes,
            changes=default_branch_changes,
            resolutions=resolutions,
        )
        branch_on_default = self.plan_direction(
            direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
            saves_schema=True,
            base_schema=ancestor_schema,
            target_schema=default_branch_schema,
            target_changes=default_branch_changes,
            changes=branch_changes,
            resolutions=resolutions,
        )
        return SchemaReplayPlan(
            default_on_branch=default_on_branch,
            branch_on_default=branch_on_default,
            final_schema=self._final_schema(
                default_branch_schema=default_branch_schema,
                default_on_branch=default_on_branch,
                branch_on_default=branch_on_default,
            ),
        )

    def plan_direction(
        self,
        *,
        direction: SchemaChangeStepDirection,
        saves_schema: bool,
        base_schema: SchemaBranch,
        target_schema: SchemaBranch,
        target_changes: Sequence[StoredSchemaChange],
        changes: Sequence[StoredSchemaChange],
        resolutions: SchemaConflictResolutions,
    ) -> tuple[PlannedStep, ...]:
        """Plan one step for each schema change of `changes`, in their order; no schema that it receives is changed.

        A schema change that cannot be applied gives its step a refusal, and the steps after it are not checked.

        Args:
            direction: With the direction `direct`, the schema changes are read as those of the branch and the
                schema as that of the default branch.
            base_schema: The schema that both sides started from.
            target_schema: The schema now of the side that the schema changes are applied to.
            target_changes: The schema changes that this side applied after `base_schema`, in the order in which it
                applied them.
            changes: The schema changes to apply, in the order in which their side applied them.

        """
        replay = self.side_reader.read(
            direction=direction,
            base_schema=base_schema,
            target_schema=target_schema,
            target_changes=target_changes,
            changes=changes,
            resolutions=resolutions,
        )
        decisions = Decisions()
        for decider in self.deciders:
            decisions = decisions.followed_by(later=decider.decide(replay=replay, decided=decisions))
        return self.step_builder.build(replay=replay, decisions=decisions, saves_schema=saves_schema)

    def _final_schema(
        self,
        *,
        default_branch_schema: SchemaBranch,
        default_on_branch: Sequence[PlannedStep],
        branch_on_default: Sequence[PlannedStep],
    ) -> SchemaBranch | None:
        if any(step.refusal is not None for step in (*default_on_branch, *branch_on_default)):
            return None
        if not branch_on_default:
            return default_branch_schema
        last_candidate = branch_on_default[-1].candidate
        return None if last_candidate is None else last_candidate.schema
