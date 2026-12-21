from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub_sdk.utils import duplicates

from infrahub.core.constants import (
    BUILTIN_SECTION_PREFIX,
    DETAILS_SECTION_NAME,
    RelationshipCardinality,
    RelationshipKind,
)

from .interface import SchemaBranchValidator

if TYPE_CHECKING:
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.schema.schema_branch import SchemaBranch

# The detail view shows a relationship of these kinds with cardinality many in its own tab, not in a section.
OWN_TAB_RELATIONSHIP_KINDS = frozenset({RelationshipKind.COMPONENT, RelationshipKind.GENERIC})


class SectionValidator(SchemaBranchValidator):
    """Refuse sections that collide or set conflicting flags, and a section on a relationship that has its own tab."""

    def check(self, schema_branch: SchemaBranch) -> None:
        for name in schema_branch.all_names:
            node = schema_branch.get(name=name, duplicate=False)
            self._validate_declarations(node=node)
            self._validate_own_tab_relationships(node=node)

    @staticmethod
    def _validate_declarations(node: MainSchemaTypes) -> None:
        # An inherited copy was already checked on the generic that declares it.
        declared_sections = node.local_sections
        section_names = [section.name for section in declared_sections]
        if duplicated := duplicates(section_names):
            raise ValueError(f"{node.kind}.sections: section names must be unique, duplicate '{duplicated[0]}'")
        if DETAILS_SECTION_NAME in section_names:
            raise ValueError(
                f"{node.kind}.sections: '{DETAILS_SECTION_NAME}' is a built-in section and cannot be declared"
            )
        for section_name in section_names:
            if section_name.startswith(BUILTIN_SECTION_PREFIX):
                raise ValueError(
                    f"{node.kind}.sections: '{section_name}' starts with the reserved prefix "
                    f"'{BUILTIN_SECTION_PREFIX}' and cannot be declared"
                )
        for section in declared_sections:
            if section.collapsed and not section.collapsible:
                raise ValueError(f"{node.kind}.sections.{section.name}: collapsed requires collapsible")

    @staticmethod
    def _validate_own_tab_relationships(node: MainSchemaTypes) -> None:
        for relationship in node.relationships:
            if (
                relationship.inherited
                or relationship.section == DETAILS_SECTION_NAME
                or relationship.kind not in OWN_TAB_RELATIONSHIP_KINDS
                or relationship.cardinality != RelationshipCardinality.MANY
            ):
                continue
            raise ValueError(
                f"{node.kind}.relationships.{relationship.name}.section: a relationship of kind "
                f"{relationship.kind.value} with cardinality many has its own tab and cannot be in "
                f"section '{relationship.section}'"
            )


class SectionReferenceValidator(SchemaBranchValidator):
    """Refuse fields that reference a section their kind does not declare or inherit."""

    def check(self, schema_branch: SchemaBranch) -> None:
        for name in schema_branch.all_names:
            self._validate_references(node=schema_branch.get(name=name, duplicate=False))

    @staticmethod
    def _validate_references(node: MainSchemaTypes) -> None:
        section_names = set(node.section_names)
        for field_list, fields in (("attributes", node.attributes), ("relationships", node.relationships)):
            for field in fields:
                if field.inherited:
                    continue
                if field.section not in section_names:
                    raise ValueError(
                        f"{node.kind}.{field_list}.{field.name}.section: "
                        f"section '{field.section}' is not declared on {node.kind}"
                    )
