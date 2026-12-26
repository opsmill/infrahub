from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.replay.planner import LeftOutOperation, PlannedStep
from infrahub.core.schema_change.replay.refusals import UNAPPLICABLE_OPERATIONS_ERRORS
from infrahub.core.schema_change.schema_elements import section_path_type, split_property_path

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.models import HashableModelDiff
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate, SchemaCandidateBuilder
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import StoredSchemaChange
    from infrahub.core.schema_change.replay.refusals import ReplayRefusalWriter
    from infrahub.core.schema_change.replay.side_replay import Decisions, Replay
    from infrahub.core.schema_change.replay.target_namer import SchemaReplayTargetNamer

PATH_TYPE_SECTIONS = {section_path_type(section): section for section in SchemaOperationSection}


class SchemaReplayStepBuilder:
    """Builds the steps of one direction from its replay and the decisions taken on it, in memory."""

    def __init__(
        self,
        candidate_builder: SchemaCandidateBuilder,
        target_namer: SchemaReplayTargetNamer,
        refusal_writer: ReplayRefusalWriter,
    ) -> None:
        self.candidate_builder = candidate_builder
        self.target_namer = target_namer
        self.refusal_writer = refusal_writer

    def build(self, *, replay: Replay, decisions: Decisions, saves_schema: bool) -> tuple[PlannedStep, ...]:
        """Return one step for each schema change of the replay, in its order; no schema that it receives is changed.

        A schema change that cannot be applied gives its step a refusal, and the steps after it are not checked.
        """
        steps = self._build_steps(replay=replay, decisions=decisions, saves_schema=saves_schema)
        # No step after a refused step is checked, so the last step has a candidate only when no step is refused.
        last_candidate = steps[-1].candidate if steps else None
        last_schema = None if last_candidate is None else last_candidate.schema
        return tuple(
            replace(
                step,
                last_schema=last_schema,
                replaced_constraints=self._replaced_constraints(step=step, later_steps=steps[index + 1 :]),
            )
            for index, step in enumerate(steps)
        )

    def _build_steps(self, *, replay: Replay, decisions: Decisions, saves_schema: bool) -> list[PlannedStep]:
        steps: list[PlannedStep] = []
        schema = replay.target_schema
        checked = True
        for change_index, schema_change in enumerate(replay.changes):
            of_schema_change = [operation for operation in replay.operations if operation.change_index == change_index]
            applied = [operation for operation in of_schema_change if operation.place not in decisions.left_out]
            operations = tuple(
                self.target_namer.on_target_names(
                    replay=replay,
                    operation=operation,
                    last_kind_names=decisions.last_kind_names,
                    last_element_names=decisions.last_element_names,
                    path_element_names=decisions.path_element_names.get(operation.place, {}),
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
                    last_schema=None,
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
            return self.refusal_writer.unapplicable_operations(error=exc)
        if candidate.validation.errors:
            return "; ".join(error.to_string() for error in candidate.validation.errors)
        return candidate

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
                and (operation.operation_type == SchemaOperationType.ELEMENT_REMOVE or operation.is_rename)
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
