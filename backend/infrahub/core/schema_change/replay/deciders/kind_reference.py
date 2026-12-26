from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.constants.schema import (
    SCHEMA_ELEMENT_NAME_PROPERTY,
    SCHEMA_KIND_PROPERTIES_NAMING_KINDS,
    SCHEMA_RELATIONSHIP_PROPERTIES_NAMING_KINDS,
    USED_BY_PROPERTY,
)
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.deciders.decider import Decider
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.replay.refusals import RENAMED_KIND_ADVICE, SIDE_TEXTS
from infrahub.core.schema_change.replay.side_replay import Decisions

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pydantic import JsonValue

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.side_replay import Replay

INHERITED_KEY = "inherited"

KIND_PROPERTIES_REFERRING_TO_KINDS = tuple(
    property_name for property_name in SCHEMA_KIND_PROPERTIES_NAMING_KINDS if property_name != USED_BY_PROPERTY
)
"""The properties of a kind that a rename of another kind can leave naming a missing kind; schema processing calculates `used_by` again."""


@dataclass(frozen=True)
class _KindReference:
    """A value of a kind, or of one of its relationships, that names another kind."""

    holder: SchemaElementKey
    property_name: str
    kind: str
    """The kind that the value names."""


class KindReferenceDecider(Decider):
    """Refuses the first rename of a kind that the target side names in a value that only the target side holds.

    The side that renamed the kind moved the references that it held, so its schema changes leave such a value naming
    a kind that the schema no longer has.
    """

    def decide(self, *, replay: Replay, decided: Decisions) -> Decisions:
        renamed_kinds = {
            origin: renamed for origin, renamed in replay.source_lineage.renamed().items() if origin.section is None
        }
        origins = {
            on_target.kind: origin
            for origin in renamed_kinds
            if (on_target := replay.target_lineage.current(origin=origin)) is not None
        }
        if not origins:
            return Decisions()
        references: dict[SchemaElementKey, _KindReference] = {}
        for reference in self._kind_references(schema=replay.target_schema):
            origin = origins.get(reference.kind)
            if origin is not None and not self._is_held_from_the_start(
                replay=replay, reference=reference, origin=origin
            ):
                references.setdefault(origin, reference)

        refusals: dict[int, str] = {}
        for operation in replay.undecided(decided=decided):
            if (
                operation.operation.operation_type != SchemaOperationType.NODE_RENAME
                or not isinstance(operation.kind, SchemaElementKey)
                or operation.kind not in references
            ):
                continue
            reference = references[operation.kind]
            description = reference.holder.description
            refusals.setdefault(
                operation.change_index,
                f"{description[0].upper()}{description[1:]} refers to the kind '{reference.kind}', which "
                f"{SIDE_TEXTS[replay.source_side]} renamed to '{renamed_kinds[operation.kind].kind}'. "
                f"{self._advice(replay=replay, holder=reference.holder)}",
            )
        return Decisions(refusals=refusals)

    def _advice(self, *, replay: Replay, holder: SchemaElementKey) -> str:
        """Return what the user does about the reference of `holder` to a kind that the source side renamed."""
        advice = RENAMED_KIND_ADVICE[replay.source_side]
        is_relationship_added_on_the_branch = (
            replay.target_side == ConflictSide.BRANCH
            and holder.section == SchemaOperationSection.RELATIONSHIPS
            and replay.target_lineage.origin(current=holder) is None
        )
        if is_relationship_added_on_the_branch:
            return f"Remove the relationship on the branch, or {advice[0].lower()}{advice[1:]}"
        return advice

    def _kind_references(self, *, schema: SchemaBranch) -> list[_KindReference]:
        """Return each value of a schema that names a kind, the kinds in the order of their names.

        A relationship that a kind inherits is left out, because schema processing copies it again from its generic.
        """
        references: list[_KindReference] = []
        for kind in sorted({*schema.nodes, *schema.generics}):
            holder = SchemaElementKey(kind=kind, section=None, name=None)
            definition = schema.get_node_or_generic_definition(name=holder.kind)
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

    def _is_held_from_the_start(self, *, replay: Replay, reference: _KindReference, origin: SchemaElementKey) -> bool:
        """Return whether the schema that both sides started from holds this value of the target side, naming the same kind.

        Args:
            origin: The kind that the value names, as that schema names it.

        """
        holder = replay.target_lineage.origin(current=reference.holder)
        if holder is None:
            return False
        definition = replay.base_schema.get_node_or_generic_definition(
            name=holder.kind, section=holder.section, field_name=holder.name
        )
        return origin.kind in self._kinds_named(value=definition.get(reference.property_name))
