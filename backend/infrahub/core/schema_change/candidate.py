from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operation_builder import LaidOverSchema
from infrahub.core.schema_change.operations import read_kind_name
from infrahub.exceptions import (
    SchemaInheritedNameTakenError,
    SchemaNameReusedError,
    SchemaNotFoundError,
    SchemaOperationsRebuildError,
    SchemaOperationTargetExistsError,
    SchemaOperationTargetNotFoundError,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.models import SchemaItemCause, SchemaUpdateValidationResult
    from infrahub.core.schema import SchemaRoot, SchemaWarning
    from infrahub.core.schema.cleared_fields import SchemaFieldClearer, SchemaFieldClears
    from infrahub.core.schema.derivation import SchemaDerivation
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.applier import SchemaChangeApplier
    from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
    from infrahub.core.schema_change.cause_linker import SchemaCauseLinker
    from infrahub.core.schema_change.operation_builder import SchemaOperationBuilder
    from infrahub.core.schema_change.operations import SchemaOperation


@dataclass(frozen=True)
class SchemaCandidate:
    operations: list[SchemaOperation]
    schema: SchemaBranch
    """The processed candidate schema: the operations applied to the branch schema."""

    validation: SchemaUpdateValidationResult
    """The diff from the branch schema to `schema`, and the migrations, constraints and errors calculated from it.

    Each migration and each constraint holds the operations that caused it.
    """

    warnings: list[SchemaWarning]
    """The warnings about the nulls that the load does not apply in full, and about the values kept for left-out keys."""


class SchemaCandidateBuilder:
    """Builds a candidate schema from user input by applying operations to the branch schema.

    It has two entry methods because the operations come from a schema file or are given, and both end with the
    same validation.
    """

    def __init__(
        self,
        clearer: SchemaFieldClearer,
        operation_builder: SchemaOperationBuilder,
        applier: SchemaChangeApplier,
        comparer: SchemaCandidateComparer,
        linker: SchemaCauseLinker,
    ) -> None:
        self.clearer = clearer
        self.operation_builder = operation_builder
        self.applier = applier
        self.comparer = comparer
        self.linker = linker

    def from_schema_root(
        self,
        *,
        branch_schema: SchemaBranch,
        schema_root: SchemaRoot,
        default_branch_schema: SchemaBranch,
        enforce_update_support: bool = True,
        clears: SchemaFieldClears,
    ) -> SchemaCandidate:
        """Build the candidate of a schema file from the operations it makes; `branch_schema` is unchanged.

        The candidate schema is the operations applied to the branch schema, and it must equal the schema file laid
        over the branch schema, kind by kind. A schema file that changes nothing gives no operation, so its candidate
        is the schema file laid over the branch schema, with nothing applied or compared. With `enforce_update_support`
        off, a change to a property that has no migration is not an error, and it gets no migration and no constraint
        check. `clears` holds the fields that the schema file sets to null: the builder clears them in the schema file laid
        over the branch schema before processing it, and returns the warnings of the clear with the candidate.

        Raises:
            ValueError: When the schema file cannot be laid over the branch schema, or when the candidate removes a
                kind that another kind still references.
            ValidationError: When processing the schema file laid over the branch schema refuses it.
            SchemaNotFoundError: When the schema file gives a kind of the branch schema an ID that the branch schema
                does not hold.
            SchemaNameReusedError: When the schema file frees a kind and gives it to another kind, including a new
                kind, or frees an attribute name of a kind, including one the kind inherits from a generic, and gives
                it to another attribute of that kind.
            SchemaInheritedNameTakenError: When the schema file renames an attribute of a generic to a name that a
                kind inheriting that attribute has, or gets in the same load, as an attribute of its own, unless the
                same load removes the kind.
            SchemaOperationsRebuildError: When the operations cannot be applied, including a malformed operation or
                a built schema that processing refuses, or when the schema they build differs from the schema file
                laid over the branch schema.

        """
        self._refuse_an_unknown_id_for_an_existing_kind(branch_schema=branch_schema, schema_root=schema_root)
        self._refuse_a_new_kind_under_a_renamed_kind(branch_schema=branch_schema, schema_root=schema_root)
        laid_over = LaidOverSchema.lay_over(branch_schema=branch_schema, schema_root=schema_root)
        # Processing copies attribute values to the generated kinds and to the kinds that inherit a generic, so the
        # clear runs before it.
        clear_result = self.clearer.apply(before=branch_schema, candidate=laid_over.schema, clears=clears)
        build_result = self.operation_builder.build(
            laid_over=laid_over, default_branch_schema=default_branch_schema, cleared=clear_result.cleared
        )
        if not build_result.diff.all and not build_result.operations:
            # Applying no operation rebuilds the branch schema, which the direct load equals when the diff is empty.
            return self._validate(
                branch_schema=branch_schema,
                operations=[],
                schema=build_result.direct_load_schema,
                derivations=[],
                enforce_update_support=enforce_update_support,
                warnings=clear_result.warnings,
            )
        self._refuse_a_reused_name(branch_schema=branch_schema, operations=build_result.operations)
        self._refuse_a_generic_rename_onto_an_inheriting_kinds_own_name(
            branch_schema=branch_schema, operations=build_result.operations
        )
        try:
            applied = self.applier.apply(
                target_schema=branch_schema,
                operations=build_result.operations,
                default_branch_schema=default_branch_schema,
            )
        except (SchemaOperationTargetNotFoundError, SchemaOperationTargetExistsError) as exc:
            raise SchemaOperationsRebuildError(kinds=[exc.kind]) from exc
        except ValueError as exc:
            # The same file laid over the branch schema was already processed without an error.
            raise SchemaOperationsRebuildError(
                kinds=sorted({operation.kind for operation in build_result.operations})
            ) from exc

        differing_kinds = self.comparer.differing_kinds(
            direct_load_schema=build_result.direct_load_schema, applied_schema=applied.schema
        )
        if differing_kinds:
            raise SchemaOperationsRebuildError(kinds=differing_kinds)
        return self._validate(
            branch_schema=branch_schema,
            operations=build_result.operations,
            schema=applied.schema,
            derivations=applied.derivations,
            enforce_update_support=enforce_update_support,
            warnings=clear_result.warnings,
        )

    def from_operations(
        self,
        *,
        branch_schema: SchemaBranch,
        operations: Sequence[SchemaOperation],
        default_branch_schema: SchemaBranch,
        enforce_update_support: bool = True,
        operation_positions: Sequence[int] | None = None,
    ) -> SchemaCandidate:
        """Build the candidate of a list of operations by applying them; `branch_schema` is unchanged.

        With `enforce_update_support` off, a change to a property that has no migration is not an error, and it gets
        no migration and no constraint check.

        Args:
            operation_positions: The stored position of each operation, in the order of `operations`, when they are
                some of the operations of a stored schema change. Each cause then names the stored position of its
                operation; without it, a cause names the index of its operation in `operations`.

        Raises:
            ValueError: When the candidate removes a kind that another kind still references, or when
                `operation_positions` does not hold one position for each operation.
            SchemaOperationTargetNotFoundError: When an operation names a kind, attribute or relationship that the
                branch schema does not have.
            SchemaOperationTargetExistsError: When an operation adds a kind, attribute or relationship that the
                branch schema already has.

        """
        if operation_positions is not None and len(operation_positions) != len(operations):
            raise ValueError(f"{len(operations)} operations cannot take {len(operation_positions)} stored positions")
        applied = self.applier.apply(
            target_schema=branch_schema, operations=operations, default_branch_schema=default_branch_schema
        )
        candidate = self._validate(
            branch_schema=branch_schema,
            operations=operations,
            schema=applied.schema,
            derivations=applied.derivations,
            enforce_update_support=enforce_update_support,
            warnings=[],
        )
        if operation_positions is None:
            return candidate
        return self._with_causes_at_stored_positions(candidate=candidate, operation_positions=operation_positions)

    def _with_causes_at_stored_positions(
        self, *, candidate: SchemaCandidate, operation_positions: Sequence[int]
    ) -> SchemaCandidate:
        validation = candidate.validation.model_copy(
            update={
                "migrations": [
                    migration.model_copy(
                        update={
                            "causes": self._causes_at_stored_positions(
                                causes=migration.causes, operation_positions=operation_positions
                            )
                        }
                    )
                    for migration in candidate.validation.migrations
                ],
                "constraints": [
                    constraint.model_copy(
                        update={
                            "causes": self._causes_at_stored_positions(
                                causes=constraint.causes, operation_positions=operation_positions
                            )
                        }
                    )
                    for constraint in candidate.validation.constraints
                ],
            }
        )
        return SchemaCandidate(
            operations=candidate.operations,
            schema=candidate.schema,
            validation=validation,
            warnings=candidate.warnings,
        )

    def _causes_at_stored_positions(
        self, *, causes: Sequence[SchemaItemCause], operation_positions: Sequence[int]
    ) -> list[SchemaItemCause]:
        return [
            cause.model_copy(update={"operation_position": operation_positions[cause.operation_position]})
            for cause in causes
        ]

    def _refuse_an_unknown_id_for_an_existing_kind(
        self, *, branch_schema: SchemaBranch, schema_root: SchemaRoot
    ) -> None:
        # Laying the file over the branch schema would replace the kind whole, which no operation states, and writing
        # the kind to the database refuses the ID with this same error.
        branch_kind_ids = branch_schema.get_all_kind_id_map(nodes_and_generics_only=True)
        known_ids = set(branch_kind_ids.values())
        for item in [*schema_root.generics, *schema_root.nodes]:
            if item.id is not None and item.kind in branch_kind_ids and item.id not in known_ids:
                raise SchemaNotFoundError(
                    branch_name=branch_schema.name,
                    identifier=item.id,
                    message=f"Unable to find the Schema associated with {item.id}, {item.kind}",
                )

    def _refuse_a_new_kind_under_a_renamed_kind(self, *, branch_schema: SchemaBranch, schema_root: SchemaRoot) -> None:
        # Laying the file over the branch schema and saving the schema both find a kind without an ID by its name, so
        # a new kind under the name of a renamed kind replaces that kind or is lost, depending on the order in the file.
        kinds_by_id = {
            kind_id: kind
            for kind, kind_id in branch_schema.get_all_kind_id_map(nodes_and_generics_only=True).items()
            if kind_id is not None
        }
        items = [*schema_root.generics, *schema_root.nodes]
        renamed_kinds = {
            kinds_by_id[item.id] for item in items if item.id in kinds_by_id and kinds_by_id[item.id] != item.kind
        }
        for item in items:
            if item.id is None and item.kind in renamed_kinds:
                raise SchemaNameReusedError(kind=item.kind)

    def _refuse_a_reused_name(self, *, branch_schema: SchemaBranch, operations: Sequence[SchemaOperation]) -> None:
        # Data migrations find attributes and the nodes of a kind by name in no fixed order, so a load must not free
        # and reuse an attribute name of the nodes of a kind, or a kind; relationship data is keyed by the identifier,
        # which a load cannot change.
        freed_kinds: set[str] = set()
        taken_kinds: set[str] = set()
        freed_attributes: dict[str, set[str]] = defaultdict(set)
        taken_attributes: dict[str, set[str]] = defaultdict(set)
        for operation in operations:
            match operation.operation_type:
                case SchemaOperationType.NODE_REMOVE:
                    freed_kinds.add(operation.kind)
                case SchemaOperationType.NODE_RENAME:
                    kind_name = read_kind_name(operation.value)
                    if kind_name is not None and kind_name.kind != operation.kind:
                        freed_kinds.add(operation.kind)
                        taken_kinds.add(kind_name.kind)
                case SchemaOperationType.ELEMENT_REMOVE if (
                    operation.section == SchemaOperationSection.ATTRIBUTES and operation.element_name
                ):
                    for kind in self._kinds_with_the_attributes_of(branch_schema=branch_schema, kind=operation.kind):
                        freed_attributes[kind].add(operation.element_name)
                case SchemaOperationType.ELEMENT_ADD if (
                    operation.section == SchemaOperationSection.ATTRIBUTES and operation.element_name
                ):
                    for kind in self._kinds_with_the_attributes_of(branch_schema=branch_schema, kind=operation.kind):
                        taken_attributes[kind].add(operation.element_name)
                case SchemaOperationType.ELEMENT_PROPERTY if (
                    operation.section == SchemaOperationSection.ATTRIBUTES
                    and operation.element_name
                    and operation.property_name == SCHEMA_ELEMENT_NAME_PROPERTY
                    and isinstance(operation.value, str)
                ):
                    for kind in self._kinds_with_the_attributes_of(branch_schema=branch_schema, kind=operation.kind):
                        freed_attributes[kind].add(operation.element_name)
                        taken_attributes[kind].add(operation.value)
                case _:
                    pass

        if reused_kinds := sorted(freed_kinds & taken_kinds):
            raise SchemaNameReusedError(kind=reused_kinds[0])
        for kind in sorted(freed_attributes):
            if reused_names := sorted(freed_attributes[kind] & taken_attributes[kind]):
                raise SchemaNameReusedError(kind=kind, section=SchemaOperationSection.ATTRIBUTES, name=reused_names[0])

    def _refuse_a_generic_rename_onto_an_inheriting_kinds_own_name(
        self, *, branch_schema: SchemaBranch, operations: Sequence[SchemaOperation]
    ) -> None:
        # The rename of a generic's attribute reaches each kind that inherits it and that the load keeps, so on a kind that
        # has its own attribute under the new name, each node would end up with two attributes of that name.
        own_names_given: dict[str, set[str]] = defaultdict(set)
        generic_renames: list[tuple[str, str, str]] = []
        removed_kinds: set[str] = set()
        for operation in operations:
            match operation.operation_type:
                case SchemaOperationType.NODE_REMOVE:
                    removed_kinds.add(operation.kind)
                case SchemaOperationType.ELEMENT_ADD if (
                    operation.section == SchemaOperationSection.ATTRIBUTES and operation.element_name
                ):
                    own_names_given[operation.kind].add(operation.element_name)
                case SchemaOperationType.ELEMENT_PROPERTY if (
                    operation.section == SchemaOperationSection.ATTRIBUTES
                    and operation.element_name
                    and operation.property_name == SCHEMA_ELEMENT_NAME_PROPERTY
                    and isinstance(operation.value, str)
                ):
                    if operation.kind in branch_schema.generics:
                        generic_renames.append((operation.kind, operation.element_name, operation.value))
                    else:
                        own_names_given[operation.kind].add(operation.value)
                case _:
                    pass

        for generic_kind, old_name, new_name in generic_renames:
            overriding_kinds = branch_schema.get_kinds_overriding_attribute(
                generic_kind=generic_kind, attribute_name=old_name
            )
            for kind in sorted(branch_schema.get_generic(name=generic_kind, duplicate=False).used_by):
                if kind in overriding_kinds or kind in removed_kinds or not branch_schema.has(name=kind):
                    continue
                own_attribute = branch_schema.get(name=kind, duplicate=False).get_attribute_or_none(name=new_name)
                owned_before_the_load = own_attribute is not None and not own_attribute.inherited
                if owned_before_the_load or new_name in own_names_given[kind]:
                    raise SchemaInheritedNameTakenError(
                        kind=kind,
                        generic_kind=generic_kind,
                        name=new_name,
                        in_same_load=not owned_before_the_load,
                    )

    def _kinds_with_the_attributes_of(self, *, branch_schema: SchemaBranch, kind: str) -> list[str]:
        # Counting a kind that overrides the attribute changes no verdict except when the load replaces that kind's own
        # attribute with the inherited one, which gets no data migration and must be refused.
        return [kind, *branch_schema.get_kinds_inheriting(name=kind)]

    def _validate(
        self,
        *,
        branch_schema: SchemaBranch,
        operations: Sequence[SchemaOperation],
        schema: SchemaBranch,
        derivations: Sequence[SchemaDerivation],
        enforce_update_support: bool,
        warnings: list[SchemaWarning],
    ) -> SchemaCandidate:
        diff = branch_schema.diff(other=schema)
        schema.validate_node_deletions(diff=diff)
        validation = branch_schema.validate_update(
            other=schema, diff=diff, enforce_update_support=enforce_update_support
        )
        linked_validation = self.linker.link(operations=operations, validation=validation, derivations=derivations)
        return SchemaCandidate(
            operations=list(operations), schema=schema, validation=linked_validation, warnings=warnings
        )
