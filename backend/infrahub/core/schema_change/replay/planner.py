from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, NamedTuple

from infrahub.core.constants.schema import (
    SCHEMA_ELEMENT_NAME_PROPERTY,
    SCHEMA_KIND_PROPERTIES_NAMING_KINDS,
    SCHEMA_RELATIONSHIP_PROPERTIES_NAMING_KINDS,
    USED_BY_PROPERTY,
)
from infrahub.core.schema.attribute_schema import AttributeSchema, get_attribute_schema_class_for_kind
from infrahub.core.schema_change.applier import ATTRIBUTE_KIND_KEY
from infrahub.core.schema_change.constants import SCHEMA_PROPERTY_PATH_SEPARATOR
from infrahub.core.schema_change.enums import (
    SchemaChangeLeftOutReason,
    SchemaChangeSource,
    SchemaChangeStepDirection,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.operations import (
    ADD_OPERATION_TYPES,
    INSTANCE_ID_KEY,
    NUMBER_POOL_ID_KEY,
    PROPERTY_OPERATION_TYPES,
    REMOVE_OPERATION_TYPES,
    SchemaOperation,
    read_kind_name,
)
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.replay.name_mover import OwnSideNames
from infrahub.core.schema_change.schema_elements import find_element, section_path_type, split_property_path
from infrahub.exceptions import (
    Error,
    SchemaNotFoundError,
    SchemaOperationTargetExistsError,
    SchemaOperationTargetNotFoundError,
    ValidationError,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pydantic import JsonValue

    from infrahub.core.models import HashableModelDiff
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate, SchemaCandidateBuilder
    from infrahub.core.schema_change.operations import KindName
    from infrahub.core.schema_change.replay.conflict_resolutions import (
        SchemaConflictResolutions,
        SchemaPropertyResolution,
    )
    from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineage, SchemaNameLineageBuilder
    from infrahub.core.schema_change.replay.name_mover import SchemaOperationNameMover

NUMBER_POOL_ATTRIBUTE_KIND = "NumberPool"
ORDER_WEIGHT_KEY = "order_weight"

INHERITED_KEY = "inherited"

DEFINITION_KEYS_OF_ONE_SIDE = frozenset({INSTANCE_ID_KEY, ORDER_WEIGHT_KEY, NUMBER_POOL_ID_KEY})
"""The values of a definition that a side sets without a stored operation, so two sides never hold the same ones."""

KIND_PROPERTIES_REFERRING_TO_KINDS = tuple(
    property_name for property_name in SCHEMA_KIND_PROPERTIES_NAMING_KINDS if property_name != USED_BY_PROPERTY
)
"""The properties of a kind that a rename of another kind can leave naming a missing kind; schema processing calculates `used_by` again."""

DIRECTION_SIDES: dict[SchemaChangeStepDirection, tuple[ConflictSide, ConflictSide]] = {
    SchemaChangeStepDirection.DEFAULT_ON_BRANCH: (ConflictSide.DEFAULT_BRANCH, ConflictSide.BRANCH),
    SchemaChangeStepDirection.BRANCH_ON_DEFAULT: (ConflictSide.BRANCH, ConflictSide.DEFAULT_BRANCH),
    SchemaChangeStepDirection.DIRECT: (ConflictSide.BRANCH, ConflictSide.DEFAULT_BRANCH),
}
"""The side that made the schema changes of a direction, then the side whose schema they are applied to."""

SIDE_TEXTS = {ConflictSide.BRANCH: "the branch", ConflictSide.DEFAULT_BRANCH: "the default branch"}

WITHOUT_THE_RENAME_ADVICE = "Make the branch's changes again on a new branch without the rename."
REBASE_ADVICE = "Rebase the branch."
UNRESOLVED_CONFLICT_ADVICE = (
    "Select the branch to keep for this conflict in a proposed change, and merge the proposed change."
)

ALREADY_REMOVED_REASONS = {
    ConflictSide.BRANCH: SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_BRANCH,
    ConflictSide.DEFAULT_BRANCH: SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_DEFAULT_BRANCH,
}
REMOVED_REASONS = {
    ConflictSide.BRANCH: SchemaChangeLeftOutReason.REMOVED_ON_BRANCH,
    ConflictSide.DEFAULT_BRANCH: SchemaChangeLeftOutReason.REMOVED_ON_DEFAULT_BRANCH,
}
ALREADY_EXISTS_REASONS = {
    ConflictSide.BRANCH: SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_BRANCH,
    ConflictSide.DEFAULT_BRANCH: SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_DEFAULT_BRANCH,
}
ADDED_AND_REMOVED_REASONS = {
    ConflictSide.BRANCH: SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_BRANCH,
    ConflictSide.DEFAULT_BRANCH: SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_DEFAULT_BRANCH,
}
ALREADY_RENAMED_REASONS = {
    ConflictSide.BRANCH: SchemaChangeLeftOutReason.ALREADY_RENAMED_ON_BRANCH,
    ConflictSide.DEFAULT_BRANCH: SchemaChangeLeftOutReason.ALREADY_RENAMED_ON_DEFAULT_BRANCH,
}
CONFLICT_RESOLVED_REASONS = {
    ConflictSide.BRANCH: SchemaChangeLeftOutReason.CONFLICT_RESOLVED_FOR_BRANCH,
    ConflictSide.DEFAULT_BRANCH: SchemaChangeLeftOutReason.CONFLICT_RESOLVED_FOR_DEFAULT_BRANCH,
}

PATH_TYPE_SECTIONS = {section_path_type(section): section for section in SchemaOperationSection}

UNAPPLICABLE_OPERATIONS_ERRORS = (
    ValueError,
    ValidationError,
    SchemaNotFoundError,
    SchemaOperationTargetNotFoundError,
    SchemaOperationTargetExistsError,
)
"""What applying operations and processing the schema they build raise for operations that the schema cannot take."""


@dataclass(frozen=True)
class StoredSchemaChange:
    """An applied schema change of one branch, with its operations in their stored order."""

    schema_change_id: str
    version: int
    summary: str
    source: SchemaChangeSource
    operations: tuple[SchemaOperation, ...]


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


@dataclass(frozen=True)
class _AddedKey:
    """A kind or an element that a side added, named by the place of its addition in the schema changes of the side."""

    change_index: int
    position: int


type _Identity = SchemaElementKey | _AddedKey
"""A kind or an element of the schema that both sides started from, by its names there, or one that a side added."""


class _ElementName(NamedTuple):
    """The name that an element has on a side at one moment, on a kind that keeps its identity through its renames."""

    kind: _Identity
    section: SchemaOperationSection
    name: str


@dataclass(frozen=True)
class _SideOperation:
    """A stored operation of a side, with the kind and the element that it acts on."""

    change_index: int
    position: int
    operation: SchemaOperation
    kind: _Identity | None
    """`None` when the side holds no such kind at that moment."""

    element: _Identity | None
    """`None` for an operation on a kind, and when the side holds no such element at that moment."""

    @property
    def place(self) -> tuple[int, int]:
        """Orders the operations of a side as the side made them."""
        return (self.change_index, self.position)

    @property
    def subject(self) -> _Identity | None:
        """The element that the operation acts on, or its kind for an operation on a kind."""
        return self.kind if self.operation.section is None else self.element


@dataclass(frozen=True)
class _KindReference:
    """A value of a kind, or of one of its relationships, that names another kind."""

    holder: SchemaElementKey
    property_name: str
    kind: str
    """The kind that the value names."""


@dataclass(frozen=True)
class _Replay:
    """The schema changes of one side to apply to the schema of the other side, with what both sides renamed."""

    direction: SchemaChangeStepDirection
    source_side: ConflictSide
    target_side: ConflictSide
    base_schema: SchemaBranch
    target_schema: SchemaBranch
    changes: tuple[StoredSchemaChange, ...]
    own_names: tuple[OwnSideNames, ...]
    """The names of the source side around each schema change of `changes`."""

    source_lineage: SchemaNameLineage
    target_lineage: SchemaNameLineage
    operations: tuple[_SideOperation, ...]
    resolutions: SchemaConflictResolutions


@dataclass(frozen=True)
class _Decisions:
    """What the rules decided for the operations and the schema changes of one direction."""

    left_out: dict[tuple[int, int], SchemaChangeLeftOutReason] = field(default_factory=dict)
    """The reason of each operation that its step does not apply, by the place of the operation."""

    refusals: dict[int, str] = field(default_factory=dict)
    """The refusal of each schema change that cannot be applied, by its index."""

    last_kind_names: dict[_AddedKey, KindName] = field(default_factory=dict)
    last_element_names: dict[_AddedKey, str] = field(default_factory=dict)
    """The name under which an added kind or element is applied, when the side renamed it afterwards."""

    def followed_by(self, later: _Decisions) -> _Decisions:
        """Return both sets of decisions, keeping these where both decide the same operation or schema change."""
        return _Decisions(
            left_out={**later.left_out, **self.left_out},
            refusals={**later.refusals, **self.refusals},
            last_kind_names={**later.last_kind_names, **self.last_kind_names},
            last_element_names={**later.last_element_names, **self.last_element_names},
        )


class SchemaReplayPlanner:
    """Plans the steps that apply the schema changes of one side to the schema of the other side, in memory."""

    def __init__(
        self,
        candidate_builder: SchemaCandidateBuilder,
        name_mover: SchemaOperationNameMover,
        lineage_builder: SchemaNameLineageBuilder,
    ) -> None:
        self.candidate_builder = candidate_builder
        self.name_mover = name_mover
        self.lineage_builder = lineage_builder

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
            default_branch_changes: The schema changes that the default branch applied after that moment.
            branch_changes: The schema changes that the branch applied.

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
        """Plan one step for each schema change of `changes`, in version order; no schema that it receives is changed.

        A schema change that cannot be applied gives its step a refusal, and the steps after it are not checked.

        Args:
            direction: With the direction `direct`, the schema changes are read as those of the branch and the
                schema as that of the default branch.
            base_schema: The schema that both sides started from.
            target_schema: The schema now of the side that the schema changes are applied to.
            target_changes: The schema changes that this side applied after `base_schema`.
            changes: The schema changes to apply.

        """
        replay = self._read_sides(
            direction=direction,
            base_schema=base_schema,
            target_schema=target_schema,
            target_changes=target_changes,
            changes=changes,
            resolutions=resolutions,
        )
        decisions = _Decisions()
        for rule in (
            self._addition_decisions,
            self._removal_decisions,
            self._rename_decisions,
            self._taken_name_decisions,
            self._conflict_decisions,
            self._number_pool_decisions,
            self._kind_reference_decisions,
            self._field_of_renamed_kind_decisions,
        ):
            decisions = decisions.followed_by(later=rule(replay=replay, decided=decisions))
        steps = self._build_steps(replay=replay, decisions=decisions, saves_schema=saves_schema)
        return tuple(
            replace(step, replaced_constraints=self._replaced_constraints(step=step, later_steps=steps[index + 1 :]))
            for index, step in enumerate(steps)
        )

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

    def _read_sides(
        self,
        *,
        direction: SchemaChangeStepDirection,
        base_schema: SchemaBranch,
        target_schema: SchemaBranch,
        target_changes: Sequence[StoredSchemaChange],
        changes: Sequence[StoredSchemaChange],
        resolutions: SchemaConflictResolutions,
    ) -> _Replay:
        ordered = tuple(sorted(changes, key=lambda schema_change: schema_change.version))
        source_lineage = self.lineage_builder.build(schema_changes=ordered)
        names_before = [
            source_lineage.before(schema_change_id=schema_change.schema_change_id) for schema_change in ordered
        ]
        names_after = [*names_before[1:], source_lineage] if ordered else []
        source_side, target_side = DIRECTION_SIDES[direction]
        return _Replay(
            direction=direction,
            source_side=source_side,
            target_side=target_side,
            base_schema=base_schema,
            target_schema=target_schema,
            changes=ordered,
            own_names=tuple(
                OwnSideNames(before=before, after=after)
                for before, after in zip(names_before, names_after, strict=True)
            ),
            source_lineage=source_lineage,
            target_lineage=self.lineage_builder.build(schema_changes=target_changes),
            operations=self._side_operations(changes=ordered, names_before=names_before, base_schema=base_schema),
            resolutions=resolutions,
        )

    def _side_operations(
        self,
        *,
        changes: Sequence[StoredSchemaChange],
        names_before: Sequence[SchemaNameLineage],
        base_schema: SchemaBranch,
    ) -> tuple[_SideOperation, ...]:
        operations: list[_SideOperation] = []
        added_kinds: dict[str, _AddedKey] = {}
        added_elements: dict[_ElementName, _AddedKey] = {}
        for change_index, schema_change in enumerate(changes):
            # An operation names its kind and its element as they were before its schema change.
            kinds_before = dict(added_kinds)
            elements_before = dict(added_elements)
            of_schema_change: list[_SideOperation] = []
            for position, operation in enumerate(schema_change.operations):
                added = _AddedKey(change_index=change_index, position=position)
                kind = self._kind_identity(
                    operation=operation,
                    added=added,
                    names_before=names_before[change_index],
                    base_schema=base_schema,
                    kinds_before=kinds_before,
                    added_kinds=added_kinds,
                )
                element = self._element_identity(
                    operation=operation,
                    kind=kind,
                    added=added,
                    names_before=names_before[change_index],
                    base_schema=base_schema,
                    elements_before=elements_before,
                    added_elements=added_elements,
                )
                if operation.operation_type == SchemaOperationType.NODE_ADD:
                    added_kinds[operation.kind] = added
                elif (
                    operation.operation_type == SchemaOperationType.ELEMENT_ADD
                    and kind is not None
                    and operation.section is not None
                    and operation.element_name is not None
                ):
                    added_elements[_ElementName(kind=kind, section=operation.section, name=operation.element_name)] = (
                        added
                    )
                of_schema_change.append(
                    _SideOperation(
                        change_index=change_index, position=position, operation=operation, kind=kind, element=element
                    )
                )
            added_kinds = self._added_kinds_after(added_kinds=added_kinds, operations=of_schema_change)
            added_elements = self._added_elements_after(added_elements=added_elements, operations=of_schema_change)
            operations.extend(of_schema_change)
        return tuple(operations)

    def _kind_identity(
        self,
        *,
        operation: SchemaOperation,
        added: _AddedKey,
        names_before: SchemaNameLineage,
        base_schema: SchemaBranch,
        kinds_before: Mapping[str, _AddedKey],
        added_kinds: Mapping[str, _AddedKey],
    ) -> _Identity | None:
        if operation.operation_type == SchemaOperationType.NODE_ADD:
            return added
        if operation.kind in kinds_before:
            return kinds_before[operation.kind]
        origin = names_before.origin(current=SchemaElementKey(kind=operation.kind, section=None, name=None))
        if origin is not None and self._holds_kind(schema=base_schema, kind=origin.kind):
            return origin
        return added_kinds.get(operation.kind)

    def _element_identity(
        self,
        *,
        operation: SchemaOperation,
        kind: _Identity | None,
        added: _AddedKey,
        names_before: SchemaNameLineage,
        base_schema: SchemaBranch,
        elements_before: Mapping[_ElementName, _AddedKey],
        added_elements: Mapping[_ElementName, _AddedKey],
    ) -> _Identity | None:
        if operation.section is None or operation.element_name is None:
            return None
        if operation.operation_type == SchemaOperationType.ELEMENT_ADD:
            return added
        if kind is None:
            return None
        element_name = _ElementName(kind=kind, section=operation.section, name=operation.element_name)
        if element_name in elements_before:
            return elements_before[element_name]
        if isinstance(kind, SchemaElementKey):
            origin = names_before.origin(
                current=SchemaElementKey(kind=operation.kind, section=operation.section, name=operation.element_name)
            )
            if origin is not None and self._holds(schema=base_schema, key=origin):
                return origin
        return added_elements.get(element_name)

    def _added_kinds_after(
        self, *, added_kinds: Mapping[str, _AddedKey], operations: Sequence[_SideOperation]
    ) -> dict[str, _AddedKey]:
        after = dict(added_kinds)
        for operation in operations:
            operation_type = operation.operation.operation_type
            if not isinstance(operation.kind, _AddedKey) or operation_type not in {
                SchemaOperationType.NODE_REMOVE,
                SchemaOperationType.NODE_RENAME,
            }:
                continue
            after = {name: added for name, added in after.items() if added != operation.kind}
            kind_name = read_kind_name(value=operation.operation.value)
            if operation_type == SchemaOperationType.NODE_RENAME and kind_name is not None:
                after[kind_name.kind] = operation.kind
        return after

    def _added_elements_after(
        self, *, added_elements: Mapping[_ElementName, _AddedKey], operations: Sequence[_SideOperation]
    ) -> dict[_ElementName, _AddedKey]:
        after = dict(added_elements)
        for operation in operations:
            is_removal = operation.operation.operation_type == SchemaOperationType.ELEMENT_REMOVE
            if (
                not isinstance(operation.element, _AddedKey)
                or operation.kind is None
                or operation.operation.section is None
                or not (is_removal or self._is_rename(operation=operation.operation))
            ):
                continue
            after = {name: added for name, added in after.items() if added != operation.element}
            new_name = operation.operation.value
            if not is_removal and isinstance(new_name, str):
                after[_ElementName(kind=operation.kind, section=operation.operation.section, name=new_name)] = (
                    operation.element
                )
        return after

    def _is_rename(self, *, operation: SchemaOperation) -> bool:
        return operation.operation_type == SchemaOperationType.NODE_RENAME or (
            operation.operation_type == SchemaOperationType.ELEMENT_PROPERTY
            and operation.property_name == SCHEMA_ELEMENT_NAME_PROPERTY
        )

    def _holds_kind(self, *, schema: SchemaBranch, kind: str) -> bool:
        return kind in schema.nodes or kind in schema.generics

    def _holds(self, *, schema: SchemaBranch, key: SchemaElementKey) -> bool:
        if not self._holds_kind(schema=schema, kind=key.kind):
            return False
        if key.section is None or key.name is None:
            return True
        node = schema.get(name=key.kind, duplicate=False)
        return find_element(node=node, section=key.section, name=key.name) is not None

    def _undecided(self, *, replay: _Replay, decided: _Decisions) -> list[_SideOperation]:
        return [operation for operation in replay.operations if operation.place not in decided.left_out]

    def _is_removed_later(
        self, *, replay: _Replay, after: _SideOperation, identities: Sequence[_Identity | None]
    ) -> bool:
        """Return whether a later operation of the same side removes one of these kinds and elements."""
        return any(
            operation.place > after.place
            and operation.operation.operation_type in REMOVE_OPERATION_TYPES
            and operation.subject is not None
            and operation.subject in identities
            for operation in replay.operations
        )

    def _addition_decisions(self, *, replay: _Replay, decided: _Decisions) -> _Decisions:
        """Decide each addition of a kind or an element under a name that the target side gave, with the later operations on it.

        The target side gave the name by an addition or, for an attribute or a relationship, by a rename. An
        attribute or a relationship that both sides then hold under one name is refused whatever its two definitions,
        and a kind is compared with the kind of the target side.
        """
        left_out: dict[tuple[int, int], SchemaChangeLeftOutReason] = {}
        refusals: dict[int, str] = {}
        last_kind_names: dict[_AddedKey, KindName] = {}
        last_element_names: dict[_AddedKey, str] = {}
        for addition in self._undecided(replay=replay, decided=decided):
            added = addition.subject
            if (
                addition.operation.operation_type not in ADD_OPERATION_TYPES
                or addition.place in left_out
                or not isinstance(added, _AddedKey)
            ):
                continue
            first_name = self._name_on_target(replay=replay, addition=addition, renames=[])
            if first_name is None or not self._is_named_by_target(
                replay=replay, key=first_name, change_index=addition.change_index
            ):
                continue
            later = [
                operation
                for operation in replay.operations
                if operation.place > addition.place and added in {operation.kind, operation.element}
            ]
            group = [addition, *later]
            if self._is_removed_later(replay=replay, after=addition, identities=[added, addition.kind]):
                for operation in group:
                    left_out[operation.place] = ADDED_AND_REMOVED_REASONS[replay.source_side]
                continue
            renames = [
                operation
                for operation in later
                if operation.subject == added and self._is_rename(operation=operation.operation)
            ]
            last_name = self._name_on_target(replay=replay, addition=addition, renames=renames)
            if last_name is None:
                continue
            last_kind_name = self._last_kind_name(renames=renames)
            if renames and not self._is_named_by_target(
                replay=replay, key=last_name, change_index=renames[-1].change_index
            ):
                for operation in renames:
                    left_out[operation.place] = SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION
                if last_kind_name is not None:
                    last_kind_names[added] = last_kind_name
                elif last_name.name is not None:
                    last_element_names[added] = last_name.name
                continue
            if last_name.section is not None:
                refusals.setdefault(
                    addition.change_index, self._one_name_refusal(replay=replay, renamed=None, element=last_name)
                )
                continue
            refusal = self._kind_addition_refusal(
                replay=replay,
                compared=[operation for operation in group if operation not in renames],
                target=last_name,
                last_kind_names={} if last_kind_name is None else {added: last_kind_name},
            )
            last_change_index = max(operation.change_index for operation in group)
            for operation in group:
                if refusal is None or operation.change_index < last_change_index:
                    left_out[operation.place] = ALREADY_EXISTS_REASONS[replay.target_side]
            if refusal is not None:
                refusals.setdefault(last_change_index, refusal)
        return _Decisions(
            left_out=left_out,
            refusals=refusals,
            last_kind_names=last_kind_names,
            last_element_names=last_element_names,
        )

    def _last_kind_name(self, *, renames: Sequence[_SideOperation]) -> KindName | None:
        kind_renames = [
            operation for operation in renames if operation.operation.operation_type == SchemaOperationType.NODE_RENAME
        ]
        return read_kind_name(value=kind_renames[-1].operation.value) if kind_renames else None

    def _name_on_target(
        self, *, replay: _Replay, addition: _SideOperation, renames: Sequence[_SideOperation]
    ) -> SchemaElementKey | None:
        """Return the names, on the target side, of an added kind or element after these renames of it.

        Returns:
            `None` for an element of a kind that the source side added or the target side removed.

        """
        operation = addition.operation
        if operation.operation_type == SchemaOperationType.NODE_ADD:
            last_kind_name = self._last_kind_name(renames=renames)
            return SchemaElementKey(
                kind=operation.kind if last_kind_name is None else last_kind_name.kind, section=None, name=None
            )
        if not isinstance(addition.kind, SchemaElementKey):
            return None
        kind_on_target = replay.target_lineage.current(origin=addition.kind)
        if kind_on_target is None:
            return None
        last_name = renames[-1].operation.value if renames else operation.element_name
        if not isinstance(last_name, str):
            return None
        return SchemaElementKey(kind=kind_on_target.kind, section=operation.section, name=last_name)

    def _is_named_by_target(self, *, replay: _Replay, key: SchemaElementKey, change_index: int) -> bool:
        """Return whether the target side holds this kind or element under a name that it gave after the schema that both sides started from.

        The target side gave the name when it added the kind or the element, or renamed an element to that name. A
        renamed element counts while the source side still holds it after its schema change at `change_index`.
        """
        if not self._holds(schema=replay.target_schema, key=key):
            return False
        origin = replay.target_lineage.origin(current=key)
        if origin is None:
            return True
        if key.name is None or origin.name == key.name:
            return False
        return replay.own_names[change_index].after.current(origin=origin) is not None

    def _one_name_refusal(self, *, replay: _Replay, renamed: SchemaElementKey | None, element: SchemaElementKey) -> str:
        """Return the refusal of two attributes or two relationships that a merge would leave under one name on a kind.

        Args:
            renamed: The element that the source side renamed to that name, as the schema that both sides started
                from names it; `None` when the source side added its element.
            element: The element of the target side, in the names of the target side.

        """
        renamed_by = {replay.source_side: renamed, replay.target_side: replay.target_lineage.origin(current=element)}
        if renamed_by[ConflictSide.BRANCH] is None and renamed_by[ConflictSide.DEFAULT_BRANCH] is None:
            return self._element_on_both_sides_refusal(element=element)
        made = {side: self._naming_text(renamed=origin, element=element) for side, origin in renamed_by.items()}
        advice = WITHOUT_THE_RENAME_ADVICE
        if renamed_by[ConflictSide.BRANCH] is None:
            advice = f"Remove '{element.name}' on the branch, or rename it on the branch."
        return (
            f"The branch {made[ConflictSide.BRANCH]}, and the default branch {made[ConflictSide.DEFAULT_BRANCH]}. "
            f"{advice}"
        )

    def _naming_text(self, *, renamed: SchemaElementKey | None, element: SchemaElementKey) -> str:
        if renamed is None:
            return f"added {element.description}"
        return f"renamed {renamed.description} to '{element.name}'"

    def _element_on_both_sides_refusal(self, *, element: SchemaElementKey) -> str:
        """Return the refusal of an attribute or a relationship that each side added under this name.

        Each side wrote its own attribute on every node of the kind, and a merge would leave such a node with both;
        a relationship follows the same rule.
        """
        ways_out = "Remove it on the branch, or rename it on the branch."
        if element.section == SchemaOperationSection.RELATIONSHIPS:
            # A renamed relationship keeps its identifier, which a kind cannot hold twice for one direction.
            ways_out = "Remove it on the branch."
        return f"Both branches added {element.description}. {ways_out}"

    def _kind_addition_refusal(
        self,
        *,
        replay: _Replay,
        compared: Sequence[_SideOperation],
        target: SchemaElementKey,
        last_kind_names: Mapping[_AddedKey, KindName],
    ) -> str | None:
        """Return why an addition cannot stand for the kind that the target side added, if it cannot.

        The addition and the later operations on it are applied in place of the kind of the target side, so both
        definitions are processed alike before they are compared.

        Args:
            compared: The addition, then the later operations of the same side on what it adds, without its renames.
            target: The kind of the target side, in the names of the target side.

        """
        operations = [
            self._on_target_names(
                replay=replay, operation=operation, last_kind_names=last_kind_names, last_element_names={}
            )
            for operation in compared
        ]
        schema = replay.target_schema.duplicate()
        schema.delete(name=target.kind)
        try:
            candidate = self.candidate_builder.from_operations(
                branch_schema=schema, operations=operations, default_branch_schema=schema
            )
        except UNAPPLICABLE_OPERATIONS_ERRORS as exc:
            return self._error_text(error=exc)
        differing_properties = self._differing_properties(
            definition=self._definition(schema=replay.target_schema, key=target),
            other=self._definition(schema=candidate.schema, key=target),
        )
        if not differing_properties:
            return None
        return (
            f"Both branches added {target.description} with different values of: {', '.join(differing_properties)}. "
            "Set the same values on the branch, or rename the kind on the branch."
        )

    def _definition(self, *, schema: SchemaBranch, key: SchemaElementKey) -> dict[str, JsonValue]:
        """Return the processed definition of a kind or an element, empty when the schema does not hold it.

        Each attribute in the definition of a kind has the parameters of its own kind, as a schema read from the
        database holds them: a schema in memory keeps the parameters of the first kind of an attribute whose kind was
        changed.
        """
        if not self._holds_kind(schema=schema, kind=key.kind):
            return {}
        node = schema.get(name=key.kind, duplicate=False)
        if key.section is None or key.name is None:
            definition: dict[str, JsonValue] = node.model_dump(mode="json")
            definition[SchemaOperationSection.ATTRIBUTES.value] = [
                self._attribute_definition(attribute=attribute) for attribute in node.attributes
            ]
            return definition
        element = find_element(node=node, section=key.section, name=key.name)
        if element is None:
            return {}
        return element.model_dump(mode="json")

    def _attribute_definition(self, *, attribute: AttributeSchema) -> dict[str, JsonValue]:
        attribute_class = get_attribute_schema_class_for_kind(kind=attribute.kind)
        return attribute_class.model_validate(attribute.model_dump()).model_dump(mode="json")

    def _differing_properties(self, *, definition: dict[str, JsonValue], other: dict[str, JsonValue]) -> list[str]:
        """Return the properties whose values differ between two definitions, without the values that only one side sets."""
        comparable = self._without_values_of_one_side(value=definition)
        other_comparable = self._without_values_of_one_side(value=other)
        if not isinstance(comparable, dict) or not isinstance(other_comparable, dict):
            return []
        return sorted(
            name for name in {*comparable, *other_comparable} if comparable.get(name) != other_comparable.get(name)
        )

    def _without_values_of_one_side(self, *, value: JsonValue) -> JsonValue:
        if isinstance(value, dict):
            return {
                name: self._without_values_of_one_side(value=item)
                for name, item in value.items()
                if name not in DEFINITION_KEYS_OF_ONE_SIDE
            }
        if isinstance(value, list):
            return [self._without_values_of_one_side(value=item) for item in value]
        return value

    def _removed_on_target(self, *, replay: _Replay, operation: _SideOperation) -> SchemaElementKey | None:
        """Return the kind or the element that the operation acts on and the target side removed, the kind first."""
        for identity in (operation.kind, operation.element):
            if isinstance(identity, SchemaElementKey) and replay.target_lineage.current(origin=identity) is None:
                return identity
        return None

    def _removal_decisions(self, *, replay: _Replay, decided: _Decisions) -> _Decisions:
        """Decide each operation on a kind or an element that the target side removed."""
        left_out: dict[tuple[int, int], SchemaChangeLeftOutReason] = {}
        refusals: dict[int, str] = {}
        for operation in self._undecided(replay=replay, decided=decided):
            removed = self._removed_on_target(replay=replay, operation=operation)
            if removed is None:
                continue
            if operation.operation.operation_type in REMOVE_OPERATION_TYPES:
                left_out[operation.place] = ALREADY_REMOVED_REASONS[replay.target_side]
            elif self._is_removed_later(
                replay=replay,
                after=operation,
                identities=[removed, SchemaElementKey(kind=removed.kind, section=None, name=None)],
            ):
                left_out[operation.place] = REMOVED_REASONS[replay.target_side]
            else:
                refusals.setdefault(operation.change_index, self._removal_refusal(replay=replay, removed=removed))
        return _Decisions(left_out=left_out, refusals=refusals)

    def _removal_refusal(self, *, replay: _Replay, removed: SchemaElementKey) -> str:
        description = removed.description
        match replay.target_side:
            case ConflictSide.DEFAULT_BRANCH:
                return (
                    f"The default branch removed {description}, which the branch changed. "
                    "Remove it on the branch as well."
                )
            case ConflictSide.BRANCH:
                return (
                    f"The branch removed {description}, which the default branch changed. Remove it on the default "
                    "branch as well, or make the branch's changes again on a new branch without the removal."
                )

    def _rename_decisions(self, *, replay: _Replay, decided: _Decisions) -> _Decisions:
        """Decide the renames of each kind and each element that both sides renamed."""
        renamed_on_target = replay.target_lineage.renamed()
        renames: dict[SchemaElementKey, list[_SideOperation]] = {}
        for operation in self._undecided(replay=replay, decided=decided):
            subject = operation.subject
            if (
                isinstance(subject, SchemaElementKey)
                and subject in renamed_on_target
                and self._is_rename(operation=operation.operation)
            ):
                renames.setdefault(subject, []).append(operation)

        left_out: dict[tuple[int, int], SchemaChangeLeftOutReason] = {}
        refusals: dict[int, str] = {}
        for subject, operations in renames.items():
            source_now = replay.source_lineage.current(origin=subject)
            if source_now is None:
                continue
            names = {
                replay.source_side: self._own_name(key=source_now),
                replay.target_side: self._own_name(key=renamed_on_target[subject]),
            }
            if names[replay.source_side] != names[replay.target_side]:
                refusals.setdefault(
                    operations[0].change_index,
                    f"Both branches renamed {subject.description}: the branch to "
                    f"'{names[ConflictSide.BRANCH]}', the default branch to '{names[ConflictSide.DEFAULT_BRANCH]}'. "
                    f"{WITHOUT_THE_RENAME_ADVICE}",
                )
            elif subject.section is None:
                for operation in operations:
                    left_out[operation.place] = ALREADY_RENAMED_REASONS[replay.target_side]
            else:
                # The diff holds no conflict for a name that both sides gave, and each side wrote its own attribute on every node.
                refusals.setdefault(
                    operations[0].change_index,
                    f"Both branches renamed {subject.description} to '{names[replay.source_side]}'. "
                    f"{WITHOUT_THE_RENAME_ADVICE}",
                )
        return _Decisions(left_out=left_out, refusals=refusals)

    def _taken_name_decisions(self, *, replay: _Replay, decided: _Decisions) -> _Decisions:
        """Refuse each rename of an attribute or a relationship to a name that the target side gave another element of the kind."""
        refusals: dict[int, str] = {}
        for operation in self._undecided(replay=replay, decided=decided):
            taken = self._taken_name(replay=replay, operation=operation)
            if taken is None:
                continue
            renamed = operation.element
            if isinstance(renamed, _AddedKey):
                renamed = None
            refusals.setdefault(
                operation.change_index, self._one_name_refusal(replay=replay, renamed=renamed, element=taken)
            )
        return _Decisions(refusals=refusals)

    def _taken_name(self, *, replay: _Replay, operation: _SideOperation) -> SchemaElementKey | None:
        """Return the element of the target side whose name a rename gives to another element, in the names of the target side.

        Returns:
            `None` for any other operation, and for a rename that the target side made too.

        """
        new_name = operation.operation.value
        if (
            operation.operation.operation_type != SchemaOperationType.ELEMENT_PROPERTY
            or operation.operation.property_name != SCHEMA_ELEMENT_NAME_PROPERTY
            or operation.operation.section is None
            or not isinstance(new_name, str)
            or not isinstance(operation.kind, SchemaElementKey)
        ):
            return None
        kind_on_target = replay.target_lineage.current(origin=operation.kind)
        if kind_on_target is None:
            return None
        taken = SchemaElementKey(kind=kind_on_target.kind, section=operation.operation.section, name=new_name)
        if not self._is_named_by_target(replay=replay, key=taken, change_index=operation.change_index):
            return None
        if replay.target_lineage.origin(current=taken) == operation.element:
            return None
        return taken

    def _own_name(self, *, key: SchemaElementKey) -> str:
        return key.kind if key.name is None else key.name

    def _conflict_decisions(self, *, replay: _Replay, decided: _Decisions) -> _Decisions:
        """Decide each operation on a property that both sides changed, from the side that the conflict selects."""
        left_out: dict[tuple[int, int], SchemaChangeLeftOutReason] = {}
        refusals: dict[int, str] = {}
        for operation in self._undecided(replay=replay, decided=decided):
            resolution = self._resolution_of(replay=replay, operation=operation)
            if resolution is None:
                continue
            if resolution.selected is None:
                refusals.setdefault(
                    operation.change_index,
                    f"The conflict on the property '{resolution.property_name}' of "
                    f"{resolution.element.description} is not resolved. {UNRESOLVED_CONFLICT_ADVICE}",
                )
            elif resolution.selected == replay.target_side:
                left_out[operation.place] = CONFLICT_RESOLVED_REASONS[replay.target_side]
        return _Decisions(left_out=left_out, refusals=refusals)

    def _resolution_of(self, *, replay: _Replay, operation: _SideOperation) -> SchemaPropertyResolution | None:
        """Return the conflict on the property that the operation sets, or on a property that holds it."""
        property_name = operation.operation.property_name
        if (
            operation.operation.operation_type not in PROPERTY_OPERATION_TYPES
            or property_name is None
            or not isinstance(operation.subject, SchemaElementKey)
        ):
            return None
        for resolution in replay.resolutions.resolutions:
            if resolution.element != operation.subject or resolution.property_name is None:
                continue
            if property_name == resolution.property_name or property_name.startswith(
                f"{resolution.property_name}{SCHEMA_PROPERTY_PATH_SEPARATOR}"
            ):
                return resolution
        return None

    def _number_pool_decisions(self, *, replay: _Replay, decided: _Decisions) -> _Decisions:
        """Refuse a NumberPool attribute added to a kind that the target side renamed, or to a generic that such a kind inherits.

        The migration of such an attribute reads the nodes of the kind through the schema that the branch it runs on
        holds in memory, which does not hold the name that the other side gave the kind.
        """
        renamed_on_target = replay.target_lineage.renamed()
        refusals: dict[int, str] = {}
        for operation in self._undecided(replay=replay, decided=decided):
            definition = operation.operation.value
            if (
                operation.operation.operation_type != SchemaOperationType.ELEMENT_ADD
                or operation.operation.section != SchemaOperationSection.ATTRIBUTES
                or not isinstance(definition, dict)
                or definition.get(ATTRIBUTE_KIND_KEY) != NUMBER_POOL_ATTRIBUTE_KIND
                or not isinstance(operation.kind, SchemaElementKey)
            ):
                continue
            source_text = SIDE_TEXTS[replay.source_side].capitalize()
            attribute_name = operation.operation.element_name
            if operation.kind in renamed_on_target:
                refusals.setdefault(
                    operation.change_index,
                    f"{source_text} added the NumberPool attribute '{attribute_name}' to "
                    f"{operation.kind.description}, which {SIDE_TEXTS[replay.target_side]} renamed to "
                    f"'{renamed_on_target[operation.kind].kind}'. {REBASE_ADVICE}",
                )
                continue
            inheriting = self._renamed_kind_inheriting(replay=replay, generic=operation.kind)
            if inheriting is not None:
                origin, renamed = inheriting
                refusals.setdefault(
                    operation.change_index,
                    f"{source_text} added the NumberPool attribute '{attribute_name}' to the generic "
                    f"'{operation.kind.kind}', and {SIDE_TEXTS[replay.target_side]} renamed {origin.description}, "
                    f"which inherits from it, to '{renamed.kind}'. {REBASE_ADVICE}",
                )
        return _Decisions(refusals=refusals)

    def _renamed_kind_inheriting(
        self, *, replay: _Replay, generic: SchemaElementKey
    ) -> tuple[SchemaElementKey, SchemaElementKey] | None:
        """Return the first kind, by its first name, that the target side renamed and that inherits from this generic there.

        Returns:
            The kind as the schema that both sides started from names it, then as the target side names it.

        """
        generic_on_target = replay.target_lineage.current(origin=generic)
        if generic_on_target is None:
            return None
        for origin, renamed in sorted(replay.target_lineage.renamed().items(), key=lambda item: item[0].kind):
            if (
                origin.section is None
                and renamed.kind in replay.target_schema.nodes
                and generic_on_target.kind
                in replay.target_schema.get_node(name=renamed.kind, duplicate=False).inherit_from
            ):
                return origin, renamed
        return None

    def _kind_reference_decisions(self, *, replay: _Replay, decided: _Decisions) -> _Decisions:
        """Refuse the first rename of a kind that the target side names in a value that only the target side holds.

        The side that renamed the kind moved the references that it held, so its schema changes leave such a value
        naming a kind that the schema no longer has.
        """
        renamed_kinds = {
            origin: renamed for origin, renamed in replay.source_lineage.renamed().items() if origin.section is None
        }
        origins = {
            on_target.kind: origin
            for origin in renamed_kinds
            if (on_target := replay.target_lineage.current(origin=origin)) is not None
        }
        if not origins:
            return _Decisions()
        references: dict[SchemaElementKey, _KindReference] = {}
        for reference in self._kind_references(schema=replay.target_schema):
            origin = origins.get(reference.kind)
            if origin is not None and not self._is_held_from_the_start(
                replay=replay, reference=reference, origin=origin
            ):
                references.setdefault(origin, reference)

        refusals: dict[int, str] = {}
        for operation in self._undecided(replay=replay, decided=decided):
            if (
                operation.operation.operation_type != SchemaOperationType.NODE_RENAME
                or not isinstance(operation.kind, SchemaElementKey)
                or operation.kind not in references
            ):
                continue
            reference = references[operation.kind]
            description = reference.holder.description
            advice = REBASE_ADVICE if replay.source_side == ConflictSide.DEFAULT_BRANCH else WITHOUT_THE_RENAME_ADVICE
            refusals.setdefault(
                operation.change_index,
                f"{description[0].upper()}{description[1:]} refers to the kind '{reference.kind}', which "
                f"{SIDE_TEXTS[replay.source_side]} renamed to '{renamed_kinds[operation.kind].kind}'. {advice}",
            )
        return _Decisions(refusals=refusals)

    def _field_of_renamed_kind_decisions(self, *, replay: _Replay, decided: _Decisions) -> _Decisions:
        """Refuse the rename of a field of a kind that the target side renamed, or of a generic that such a kind inherits.

        The merge applies the kind migration and the rename of the field to different vertices of each node, so a read
        of such a node can return the value from before the branch.
        """
        renamed_on_target = replay.target_lineage.renamed()
        refusals: dict[int, str] = {}
        for operation in self._undecided(replay=replay, decided=decided):
            new_name = operation.operation.value
            if (
                operation.operation.operation_type != SchemaOperationType.ELEMENT_PROPERTY
                or operation.operation.property_name != SCHEMA_ELEMENT_NAME_PROPERTY
                or operation.operation.section is None
                or not isinstance(new_name, str)
                or not isinstance(operation.kind, SchemaElementKey)
            ):
                continue
            field = SchemaElementKey(
                kind=operation.operation.kind,
                section=operation.operation.section,
                name=operation.operation.element_name,
            )
            renaming = f"{SIDE_TEXTS[replay.source_side].capitalize()} renamed {field.description} to '{new_name}'"
            target_text = SIDE_TEXTS[replay.target_side]
            if operation.kind in renamed_on_target:
                refusals.setdefault(
                    operation.change_index,
                    f"{renaming}, and {target_text} renamed {operation.kind.description} to "
                    f"'{renamed_on_target[operation.kind].kind}'. {WITHOUT_THE_RENAME_ADVICE}",
                )
                continue
            inheriting = self._renamed_kind_inheriting(replay=replay, generic=operation.kind)
            if inheriting is not None:
                origin, renamed = inheriting
                refusals.setdefault(
                    operation.change_index,
                    f"{renaming}, and {target_text} renamed {origin.description}, which inherits from "
                    f"'{operation.kind.kind}', to '{renamed.kind}'. {WITHOUT_THE_RENAME_ADVICE}",
                )
        return _Decisions(refusals=refusals)

    def _kind_references(self, *, schema: SchemaBranch) -> list[_KindReference]:
        """Return each value of a schema that names a kind, the kinds in the order of their names.

        A relationship that a kind inherits is left out, because schema processing copies it again from its generic.
        """
        references: list[_KindReference] = []
        for kind in sorted({*schema.nodes, *schema.generics}):
            holder = SchemaElementKey(kind=kind, section=None, name=None)
            definition = self._definition(schema=schema, key=holder)
            references.extend(
                self._references_of(
                    holder=holder, definition=definition, property_names=KIND_PROPERTIES_REFERRING_TO_KINDS
                )
            )
            relationships = definition.get(SchemaOperationSection.RELATIONSHIPS.value)
            for relationship in relationships if isinstance(relationships, list) else []:
                if not isinstance(relationship, dict) or relationship.get(INHERITED_KEY) is True:
                    continue
                name = relationship.get(SCHEMA_ELEMENT_NAME_PROPERTY)
                if isinstance(name, str):
                    references.extend(
                        self._references_of(
                            holder=SchemaElementKey(kind=kind, section=SchemaOperationSection.RELATIONSHIPS, name=name),
                            definition=relationship,
                            property_names=SCHEMA_RELATIONSHIP_PROPERTIES_NAMING_KINDS,
                        )
                    )
        return references

    def _references_of(
        self, *, holder: SchemaElementKey, definition: Mapping[str, JsonValue], property_names: Sequence[str]
    ) -> list[_KindReference]:
        return [
            _KindReference(holder=holder, property_name=property_name, kind=kind)
            for property_name in property_names
            for kind in self._kinds_named(value=definition.get(property_name))
        ]

    def _kinds_named(self, *, value: JsonValue) -> list[str]:
        if isinstance(value, str):
            return [value]
        if isinstance(value, list):
            return [kind for kind in value if isinstance(kind, str)]
        return []

    def _is_held_from_the_start(self, *, replay: _Replay, reference: _KindReference, origin: SchemaElementKey) -> bool:
        """Return whether the schema that both sides started from holds this value of the target side, naming the same kind.

        Args:
            origin: The kind that the value names, as that schema names it.

        """
        holder = replay.target_lineage.origin(current=reference.holder)
        if holder is None:
            return False
        definition = self._definition(schema=replay.base_schema, key=holder)
        return origin.kind in self._kinds_named(value=definition.get(reference.property_name))

    def _on_target_names(
        self,
        *,
        replay: _Replay,
        operation: _SideOperation,
        last_kind_names: Mapping[_AddedKey, KindName],
        last_element_names: Mapping[_AddedKey, str],
    ) -> SchemaOperation:
        """Return a stored operation in the names of the schema that it is applied to."""
        (moved,) = self.name_mover.move(
            operations=[operation.operation],
            lineage=replay.target_lineage,
            ancestor_schema=replay.base_schema,
            own_names=replay.own_names[operation.change_index],
        )
        update: dict[str, JsonValue] = {}
        kind_name = last_kind_names.get(operation.kind) if isinstance(operation.kind, _AddedKey) else None
        if kind_name is not None:
            update["kind"] = kind_name.kind
            if moved.operation_type == SchemaOperationType.NODE_ADD and isinstance(moved.value, dict):
                update["value"] = {**moved.value, **kind_name.to_value()}
        element_name = last_element_names.get(operation.element) if isinstance(operation.element, _AddedKey) else None
        if element_name is not None:
            update["element_name"] = element_name
            if moved.operation_type == SchemaOperationType.ELEMENT_ADD and isinstance(moved.value, dict):
                update["value"] = {**moved.value, SCHEMA_ELEMENT_NAME_PROPERTY: element_name}
        return moved.model_copy(update=update) if update else moved

    def _build_steps(self, *, replay: _Replay, decisions: _Decisions, saves_schema: bool) -> list[PlannedStep]:
        steps: list[PlannedStep] = []
        schema = replay.target_schema
        checked = True
        for change_index, schema_change in enumerate(replay.changes):
            of_schema_change = [operation for operation in replay.operations if operation.change_index == change_index]
            applied = [operation for operation in of_schema_change if operation.place not in decisions.left_out]
            operations = tuple(
                self._on_target_names(
                    replay=replay,
                    operation=operation,
                    last_kind_names=decisions.last_kind_names,
                    last_element_names=decisions.last_element_names,
                )
                for operation in applied
            )
            operation_positions = tuple(operation.position for operation in applied)
            candidate: SchemaCandidate | None = None
            refusal: str | None = None
            if checked:
                refusal = decisions.refusals.get(change_index)
            if checked and refusal is None:
                built = self._candidate_or_refusal(
                    schema=schema,
                    schema_change=schema_change,
                    operations=operations,
                    operation_positions=operation_positions,
                )
                if isinstance(built, str):
                    refusal = built
                else:
                    candidate = built
            steps.append(
                PlannedStep(
                    direction=replay.direction,
                    schema_change=schema_change,
                    operations=operations,
                    operation_positions=operation_positions,
                    left_out=tuple(
                        LeftOutOperation(
                            position=operation.position,
                            operation=operation.operation,
                            reason=decisions.left_out[operation.place],
                        )
                        for operation in of_schema_change
                        if operation.place in decisions.left_out
                    ),
                    origin_schema=schema if checked else None,
                    candidate=candidate,
                    replaced_constraints=frozenset(),
                    refusal=refusal,
                    checked=checked,
                    saves_schema=saves_schema,
                )
            )
            if candidate is None:
                checked = False
            else:
                schema = candidate.schema
        return steps

    def _candidate_or_refusal(
        self,
        *,
        schema: SchemaBranch,
        schema_change: StoredSchemaChange,
        operations: Sequence[SchemaOperation],
        operation_positions: Sequence[int],
    ) -> SchemaCandidate | str:
        """Return the candidate of the operations applied to a schema, or why the schema cannot take them."""
        try:
            candidate = self.candidate_builder.from_operations(
                branch_schema=schema,
                operations=operations,
                default_branch_schema=schema,
                enforce_update_support=schema_change.source != SchemaChangeSource.CORE_SCHEMA_UPDATE,
                operation_positions=operation_positions,
            )
        except UNAPPLICABLE_OPERATIONS_ERRORS as exc:
            return self._error_text(error=exc)
        if candidate.validation.errors:
            return "; ".join(error.to_string() for error in candidate.validation.errors)
        return candidate

    def _error_text(self, *, error: Exception) -> str:
        return error.message if isinstance(error, Error) else str(error)

    def _replaced_constraints(self, *, step: PlannedStep, later_steps: Sequence[PlannedStep]) -> frozenset[SchemaPath]:
        """Return the path of each constraint of a step whose value, element or kind a later step changes."""
        if step.candidate is None:
            return frozenset()
        return frozenset(
            constraint.path
            for constraint in step.candidate.validation.constraints
            if any(
                later.candidate is not None
                and self._replaces(candidate=later.candidate, operations=later.operations, path=constraint.target_path)
                for later in later_steps
            )
        )

    def _replaces(self, *, candidate: SchemaCandidate, operations: Sequence[SchemaOperation], path: SchemaPath) -> bool:
        if self._renames_or_removes(operations=operations, path=path):
            return True
        kind_diff = candidate.validation.diff.changed.get(path.schema_kind)
        if kind_diff is None or path.property_name is None:
            return False
        property_path = split_property_path(path.property_name)
        section = PATH_TYPE_SECTIONS.get(path.path_type)
        if section is not None and path.field_name is not None:
            property_path = [section.value, path.field_name, *property_path]
        return self._changes(diff=kind_diff, property_path=property_path)

    def _renames_or_removes(self, *, operations: Sequence[SchemaOperation], path: SchemaPath) -> bool:
        """Return whether an operation renames or removes the kind of a schema path, or the element that it names."""
        section = PATH_TYPE_SECTIONS.get(path.path_type)
        for operation in operations:
            if operation.kind != path.schema_kind:
                continue
            if operation.operation_type in {SchemaOperationType.NODE_REMOVE, SchemaOperationType.NODE_RENAME}:
                return True
            if (
                section is not None
                and operation.section == section
                and operation.element_name == path.field_name
                and (
                    operation.operation_type == SchemaOperationType.ELEMENT_REMOVE
                    or self._is_rename(operation=operation)
                )
            ):
                return True
        return False

    def _changes(self, *, diff: HashableModelDiff, property_path: Sequence[str]) -> bool:
        """Return whether a difference changes the value at a property path, or a value that holds it."""
        name, *nested_path = property_path
        if name not in diff.changed:
            return False
        nested_diff = diff.changed[name]
        return nested_diff is None or not nested_path or self._changes(diff=nested_diff, property_path=nested_path)
