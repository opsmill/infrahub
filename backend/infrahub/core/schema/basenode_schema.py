from __future__ import annotations

import hashlib
import keyword
from collections import defaultdict
from dataclasses import asdict, dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, Literal, NoReturn, overload

from infrahub_sdk.utils import compare_lists, intersection
from pydantic import ConfigDict, ValidationError, field_validator

from infrahub.computed_attribute.jinja2 import InfrahubJinja2Template
from infrahub.core.constants import HashableModelState, RelationshipCardinality, RelationshipKind
from infrahub.core.constants.schema import (
    DEFAULT_FILTER_PROPERTY,
    DISPLAY_LABEL_ATTRIBUTE_NAME,
    DISPLAY_LABELS_PROPERTY,
    HFID_ATTRIBUTE_NAME,
    HUMAN_FRIENDLY_ID_PROPERTY,
    ORDER_BY_PROPERTY,
    SCHEMA_ATTRIBUTE_PATH_MAX_SEGMENTS,
    SCHEMA_RELATIONSHIP_PATH_MAX_SEGMENTS,
    UNIQUENESS_CONSTRAINTS_PROPERTY,
)
from infrahub.core.models import HashableModel, HashableModelDiff
from infrahub.exceptions import SchemaDerivationError

from .attribute_schema import AttributeSchema, get_attribute_schema_class_for_kind
from .generated.base_node_schema import GeneratedBaseNodeSchema
from .relationship_schema import RelationshipSchema

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable
    from typing import Self

    from pydantic.config import JsonDict

    from infrahub.core.schema import GenericSchema, NodeSchema
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema.section import SectionSchema


NODE_METADATA_ATTRIBUTES = ["_source", "_owner"]
NODE_PROPERTY_ATTRIBUTES = [DISPLAY_LABEL_ATTRIBUTE_NAME, HFID_ATTRIBUTE_NAME]
INHERITED = "INHERITED"

SCHEMA_PATH_PROPERTIES = (
    UNIQUENESS_CONSTRAINTS_PROPERTY,
    HUMAN_FRIENDLY_ID_PROPERTY,
    DISPLAY_LABELS_PROPERTY,
    ORDER_BY_PROPERTY,
    DEFAULT_FILTER_PROPERTY,
)
"""The properties of a kind whose values are paths that start with the name of an attribute or a relationship."""

SCHEMA_PATH_FIELD_SEPARATOR = "__"
"""The separator after the name of the attribute or the relationship that a schema path starts with."""


class EmptyTextUpdate(Enum):
    """What an empty string does to an optional text field when a schema update is merged."""

    CLEARS = "clears"
    IS_A_VALUE = "is_a_value"


OPTIONAL_TEXT_FIELDS: dict[str, EmptyTextUpdate] = {
    "default_filter": EmptyTextUpdate.CLEARS,
    "description": EmptyTextUpdate.CLEARS,
    "label": EmptyTextUpdate.CLEARS,
    "menu_placement": EmptyTextUpdate.CLEARS,
    "documentation": EmptyTextUpdate.CLEARS,
    "parent": EmptyTextUpdate.IS_A_VALUE,
    "children": EmptyTextUpdate.IS_A_VALUE,
}


def schema_path_field_name(schema_path: str) -> str:
    """Return the name of the attribute or the relationship that a schema path starts with."""
    return schema_path.split(SCHEMA_PATH_FIELD_SEPARATOR, maxsplit=1)[0]


@dataclass(frozen=True)
class SchemaPathListChange:
    """A list of schema paths of a kind before and after a rewrite of attribute and relationship names.

    Raises:
        SchemaDerivationError: When the two values are equal.

    """

    before: list[str]
    after: list[str]

    def __post_init__(self) -> None:
        if self.before == self.after:
            raise SchemaDerivationError(rule="A change of a list of schema paths holds two different values")


@dataclass(frozen=True)
class DefaultFilterChange:
    """The default filter of a kind before and after a rewrite of attribute and relationship names.

    Raises:
        SchemaDerivationError: When the two values are equal.

    """

    before: str
    after: str | None
    """`None` when the rewrite removed the attribute or the relationship that the filter starts with."""

    def __post_init__(self) -> None:
        if self.before == self.after:
            raise SchemaDerivationError(rule="A change of a default filter holds two different values")


@dataclass(frozen=True)
class RewrittenUniquenessConstraint:
    """A uniqueness constraint that a rewrite of attribute and relationship names wrote."""

    paths: list[str]
    made_from: list[list[str]]
    """The constraints before the rewrite that it turned into this one, in their order."""


@dataclass(frozen=True)
class UniquenessConstraintsChange:
    """The uniqueness constraints of a kind before a rewrite of attribute and relationship names, and those it wrote.

    Raises:
        SchemaDerivationError: When the constraints after equal those before, or a rewritten constraint is made from
            no constraint or from one that is not before.

    """

    before: list[list[str]]
    rewritten: list[RewrittenUniquenessConstraint]
    """A constraint before that lost every path is in `made_from` of none of them."""

    def __post_init__(self) -> None:
        if self.after == self.before:
            raise SchemaDerivationError(rule="A change of the uniqueness constraints holds two different values")
        for constraint in self.rewritten:
            if not constraint.made_from or any(paths not in self.before for paths in constraint.made_from):
                raise SchemaDerivationError(
                    rule=(
                        f"The rewritten uniqueness constraint {constraint.paths} is made from one or more constraints "
                        "before the rewrite"
                    )
                )

    @property
    def after(self) -> list[list[str]]:
        return [constraint.paths for constraint in self.rewritten]


@dataclass(frozen=True)
class SchemaPathRewrite:
    """The path properties of a kind that a rewrite of attribute and relationship names changed.

    A property that the rewrite left as it was, or did not rewrite, is `None`.
    """

    kind: str
    uniqueness_constraints: UniquenessConstraintsChange | None = None
    human_friendly_id: SchemaPathListChange | None = None
    display_labels: SchemaPathListChange | None = None
    order_by: SchemaPathListChange | None = None
    default_filter: DefaultFilterChange | None = None


def _json_schema_extra(schema: JsonDict) -> None:
    """Mutate the generated JSON Schema in place to:

    - allow `null` for `display_labels`
    - mark the non-null branch as deprecated.

    """
    props = schema.get("properties")
    if not isinstance(props, dict):
        return
    dl = props.get("display_labels")
    if not isinstance(dl, dict):
        return

    if "anyOf" in dl:
        dl["anyOf"] = [
            {
                "type": "array",
                "items": {
                    "type": "string",
                    "deprecationMessage": "display_labels are deprecated use display_label instead",
                },
            },
            {"type": "null"},
        ]


class BaseNodeSchema(GeneratedBaseNodeSchema):
    # The hash and the diff read the sections in their declared order, which the base hash would sort.
    _exclude_from_hash: list[str] = ["attributes", "relationships", "sections"]
    _sort_by: list[str] = ["namespace", "name"]

    model_config = ConfigDict(extra="forbid", json_schema_extra=_json_schema_extra)

    @staticmethod
    def _enhance_attribute_validation_error(exc: ValidationError, attr_name: str, idx: int) -> NoReturn:
        """Enhance validation error with attribute name and correct index in location path.

        Raises:
            from_exception_data: ValidationError rebuilt with enriched location and input metadata derived from the original error.

        """
        errors = []
        for error in exc.errors():
            error_copy = error.copy()
            # Insert the correct list index at the start of the location path
            error_copy["loc"] = (idx,) + error["loc"]
            nested_path = ".".join(str(item) for item in error["loc"])
            error_copy["input"] = f"[{attr_name}.{nested_path}]: {error.get('input', 'N/A')}"
            errors.append(error_copy)
        raise ValidationError.from_exception_data(title=exc.title, line_errors=errors) from exc

    @property
    def is_schema_node(self) -> bool:
        """Tell if this node represent a part of the schema. Not to confuse this with `is_node_schema`."""
        return self.namespace == "Schema"

    @property
    def is_node_schema(self) -> bool:
        return False

    @property
    def is_generic_schema(self) -> bool:
        return False

    @property
    def is_profile_schema(self) -> bool:
        return False

    @property
    def is_ip_prefix(self) -> bool:
        return False

    @property
    def is_ip_address(self) -> bool:
        return False

    @property
    def is_file_object(self) -> bool:
        return False

    @property
    def kind(self) -> str:
        if self.namespace == "Attribute":
            return self.name
        return self.namespace + self.name

    @property
    def concrete_kinds(self) -> tuple[str, ...]:
        """The concrete kinds this schema stands for: itself, unless a generic expands to its implementations."""
        return (self.kind,)

    @property
    def menu_title(self) -> str:
        return self.label or self.name

    def get_id(self) -> str:
        if self.id:
            return self.id
        raise ValueError(f"id is not defined on {self.kind}")

    def get_labels(self) -> list[str]:
        """Return the graph labels carried by a vertex of this kind.

        Subclasses that support inheritance extend this with their generics.
        """
        return [self.kind]

    def __hash__(self) -> int:
        """Return a hash of the object.

        Be careful hash generated from hash() have a salt by default and they will not be the same across run.
        """
        return hash(self.get_hash())

    @field_validator("sections", mode="before")
    @classmethod
    def set_missing_sections_to_empty(cls, raw_sections: Any) -> Any:
        """Accept a node stored before sections existed, which has no value for them."""
        return [] if raw_sections is None else raw_sections

    @field_validator("attributes", mode="before")
    @classmethod
    def set_attribute_type(cls, raw_attributes: Any) -> Any:
        if not isinstance(raw_attributes, list):
            return raw_attributes
        attribute_schemas_with_types: list[Any] = []
        for idx, raw_attr in enumerate(raw_attributes):
            if not isinstance(raw_attr, (dict, AttributeSchema)):
                attribute_schemas_with_types.append(raw_attr)
                continue
            if isinstance(raw_attr, dict):
                kind = raw_attr["kind"]
                attr_name = raw_attr["name"]
                attribute_type_class = get_attribute_schema_class_for_kind(kind=kind)
                try:
                    attribute_schemas_with_types.append(attribute_type_class(**raw_attr))
                except ValidationError as exc:
                    cls._enhance_attribute_validation_error(exc, attr_name, idx)
                continue

            attr_name = raw_attr.name
            expected_attr_schema_class = get_attribute_schema_class_for_kind(kind=raw_attr.kind)
            if not isinstance(raw_attr, expected_attr_schema_class):
                try:
                    final_attr = expected_attr_schema_class(**raw_attr.model_dump())
                except ValidationError as exc:
                    cls._enhance_attribute_validation_error(exc, attr_name, idx)
            else:
                final_attr = raw_attr
            attribute_schemas_with_types.append(final_attr)
        return attribute_schemas_with_types

    def to_dict(self) -> dict:
        data = self.model_dump(
            exclude_unset=True, exclude_none=True, exclude_defaults=True, exclude={"attributes", "relationships"}
        )
        for field_name, value in data.items():
            if isinstance(value, Enum):
                data[field_name] = value.value
        data["attributes"] = [attr.to_dict() for attr in self.attributes]
        data["relationships"] = [rel.to_dict() for rel in self.relationships]
        return data

    def get_hash(self, display_values: bool = False) -> str:
        """Extend the Hash Calculation to account for attributes and relationships."""
        md5hash = hashlib.md5(usedforsecurity=False)
        md5hash.update(super().get_hash(display_values=display_values).encode())

        for attr_name in sorted(self.attribute_names):
            md5hash.update(self.get_attribute(name=attr_name).get_hash(display_values=display_values).encode())

        for rel_name in sorted(self.relationship_names):
            md5hash.update(self.get_relationship(name=rel_name).get_hash(display_values=display_values).encode())

        for section in self.sections:
            md5hash.update(section.get_hash().encode())

        return md5hash.hexdigest()

    def diff(self, other: Self) -> HashableModelDiff:
        """Extend the Diff Calculation to account for attributes and relationships."""
        node_diff = super().diff(other=other)

        # Attribute
        attrs_diff = self._diff_element(
            other=other,
            get_func=BaseNodeSchema.get_attribute,
            get_map_func=BaseNodeSchema.get_attributes_name_id_map,
            obj_type=AttributeSchema,
        )
        # Relationships
        rels_diff = self._diff_element(
            other=other,
            get_func=BaseNodeSchema.get_relationship,
            get_map_func=BaseNodeSchema.get_relationship_name_id_map,
            obj_type=RelationshipSchema,
        )

        # Infrahub provides the built-in sections, so a schema load never changes them.
        if self._declared_section_hashes() != other._declared_section_hashes():
            node_diff.changed["sections"] = None
        if attrs_diff.has_diff:
            node_diff.changed["attributes"] = attrs_diff
        if rels_diff.has_diff:
            node_diff.changed["relationships"] = rels_diff

        return node_diff

    def _diff_element(
        self,
        other: Self,
        get_func: Callable,
        get_map_func: Callable,
        obj_type: type[AttributeSchema | RelationshipSchema],
    ) -> HashableModelDiff:
        """The goal of this function is to reduce the amount of code duplicated between Attribute and Relationship to calculate a diff.

        The logic is the same for both, except that the functions we are using to access these objects are differents.

        Elements that share an ID on both sides are matched by ID.
        All other elements are matched by name, also when the two sides carry different IDs.

        """
        # Build a mapping between name and id for all element as well as the reverse mapping to make it easy to access the data
        local_map: dict[str, str] = get_map_func(self)
        other_map: dict[str, str] = get_map_func(other)

        reversed_map_local = dict(map(reversed, local_map.items()))
        reversed_map_other = dict(map(reversed, other_map.items()))

        # Identify which elements are using the same id on both sides
        clean_local_ids = [id for id in local_map.values() if id is not None and id != INHERITED]
        clean_other_ids = [id for id in other_map.values() if id is not None and id != INHERITED]
        shared_ids = intersection(list1=clean_local_ids, list2=clean_other_ids)

        # Identify which elements are present on both side based on the name
        local_names = [name for name, id in local_map.items() if id not in shared_ids]
        other_names = [name for name, id in other_map.items() if id not in shared_ids]
        present_both, present_local, present_other = compare_lists(list1=local_names, list2=other_names)

        elements_diff = HashableModelDiff()
        if present_local:
            elements_diff.added = dict.fromkeys(present_local)
        if present_other:
            elements_diff.removed = dict.fromkeys(present_other)

        # Process element b
        for name in sorted(present_both):
            local_element: obj_type = get_func(self, name=name)
            other_element: obj_type = get_func(other, name=name)
            element_diff = local_element.diff(other_element)
            if element_diff.has_diff:
                elements_diff.changed[name] = element_diff

        for element_id in shared_ids:
            local_element: obj_type = get_func(self, name=reversed_map_local[element_id])
            other_element: obj_type = get_func(other, name=reversed_map_other[element_id])
            element_diff = local_element.diff(other_element)
            if element_diff.has_diff:
                elements_diff.changed[reversed_map_local[element_id]] = element_diff

        return elements_diff

    @overload
    def get_field(self, name: str, raise_on_error: Literal[True] = True) -> AttributeSchema | RelationshipSchema: ...

    @overload
    def get_field(
        self, name: str, raise_on_error: Literal[False] = False
    ) -> AttributeSchema | RelationshipSchema | None: ...

    def get_field(self, name: str, raise_on_error: bool = True) -> AttributeSchema | RelationshipSchema | None:
        if name in NODE_PROPERTY_ATTRIBUTES:
            return self.get_attribute(name=name)

        if field := self.get_attribute_or_none(name=name):
            return field

        if field := self.get_relationship_or_none(name=name):
            return field

        if raise_on_error:
            raise ValueError(f"Unable to find the field {name}")

        return None

    def get_attribute(self, name: str) -> AttributeSchema:
        if name == HFID_ATTRIBUTE_NAME:
            return AttributeSchema(name=HFID_ATTRIBUTE_NAME, kind="List", optional=True, branch=self.branch)
        if name == DISPLAY_LABEL_ATTRIBUTE_NAME:
            return AttributeSchema(name=DISPLAY_LABEL_ATTRIBUTE_NAME, kind="Text", optional=True, branch=self.branch)

        for item in self.attributes:
            if item.name == name:
                return item

        raise ValueError(f"Unable to find the attribute {name}")

    def get_attribute_or_none(self, name: str) -> AttributeSchema | None:
        for item in self.attributes:
            if item.name == name:
                return item
        return None

    def get_attribute_by_id(self, id: str) -> AttributeSchema:
        for item in self.attributes:
            if item.id == id:
                return item
            # Also check source_attribute_id for inherited attributes
            if item.inherited and item.source_attribute_id == id:
                return item

        raise ValueError(f"Unable to find the attribute with the ID: {id}")

    def get_relationship(self, name: str) -> RelationshipSchema:
        for item in self.relationships:
            if item.name == name:
                return item
        raise ValueError(f"Unable to find the relationship {name}")

    def get_relationship_by_id(self, id: str) -> RelationshipSchema:
        for item in self.relationships:
            if item.id == id:
                return item

        raise ValueError(f"Unable to find the relationship with the ID: {id}")

    def get_relationship_or_none(self, name: str) -> RelationshipSchema | None:
        for item in self.relationships:
            if item.name == name:
                return item
        return None

    @overload
    def get_relationship_by_identifier(self, id: str, raise_on_error: Literal[True] = True) -> RelationshipSchema: ...

    @overload
    def get_relationship_by_identifier(
        self, id: str, raise_on_error: Literal[False] = False
    ) -> RelationshipSchema | None: ...

    def get_relationship_by_identifier(self, id: str, raise_on_error: bool = True) -> RelationshipSchema | None:
        for item in self.relationships:
            if item.identifier == id:
                return item

        if not raise_on_error:
            return None

        raise ValueError(f"Unable to find the relationship {id}")

    def get_relationships_by_identifier(self, id: str) -> list[RelationshipSchema]:
        """Return a list of relationship instead of a single one."""
        rels: list[RelationshipSchema] = [item for item in self.relationships if item.identifier == id]

        return rels

    def get_relationships_of_kind(self, relationship_kinds: Iterable[RelationshipKind]) -> list[RelationshipSchema]:
        return [r for r in self.relationships if r.kind in relationship_kinds]

    def get_attributes_name_id_map(self) -> dict[str, str]:
        name_id_map = {}
        for attr in self.attributes:
            if attr.inherited:
                # Use source_attribute_id for rename detection if available
                name_id_map[attr.name] = attr.source_attribute_id or INHERITED
            else:
                name_id_map[attr.name] = attr.id
        return name_id_map

    def get_relationship_name_id_map(self) -> dict[str, str]:
        name_id_map = {}
        for rel in self.relationships:
            name_id_map[rel.name] = INHERITED if rel.inherited else rel.id
        return name_id_map

    @property
    def has_parent_relationship(self) -> bool:
        return any(rel.kind == RelationshipKind.PARENT for rel in self.relationships)

    @property
    def valid_input_names(self) -> list[str]:
        return self.attribute_names + self.relationship_names + NODE_METADATA_ATTRIBUTES + NODE_PROPERTY_ATTRIBUTES

    @property
    def valid_local_names(self) -> list[str]:
        return self.local_attribute_names + self.local_relationship_names + NODE_METADATA_ATTRIBUTES

    @property
    def attribute_names(self) -> list[str]:
        return [item.name for item in self.attributes]

    @property
    def relationship_names(self) -> list[str]:
        return [item.name for item in self.relationships]

    @property
    def mandatory_input_names(self) -> list[str]:
        return self.mandatory_attribute_names + self.mandatory_relationship_names

    @property
    def mandatory_attribute_names(self) -> list[str]:
        return [item.name for item in self.attributes if not item.optional and item.default_value is None]

    @property
    def mandatory_relationship_names(self) -> list[str]:
        return [item.name for item in self.relationships if not item.optional]

    @property
    def local_attributes(self) -> list[AttributeSchema]:
        return [item for item in self.attributes if not item.inherited]

    @property
    def local_attribute_names(self) -> list[str]:
        return [item.name for item in self.local_attributes]

    @property
    def local_relationships(self) -> list[RelationshipSchema]:
        return [item for item in self.relationships if not item.inherited]

    @property
    def local_relationship_names(self) -> list[str]:
        return [item.name for item in self.local_relationships]

    @property
    def unique_attributes(self) -> list[AttributeSchema]:
        return [item for item in self.attributes if item.unique]

    @classmethod
    def convert_path_to_graphql_fields(cls, path: str) -> dict:
        subpaths = path.split("__", maxsplit=1)
        fields = {}
        if len(subpaths) == 1:
            fields[subpaths[0]] = None
        elif len(subpaths) == 2:
            fields[subpaths[0]] = cls.convert_path_to_graphql_fields(path=subpaths[1])
        return fields

    def generate_fields_for_display_label(self) -> dict | None:
        """Generate a dictionary containing the list of fields that are required.

        to generate the display_label.

        If neither display_label nor display_labels is defined, we return None which equal to everything.
        """
        return self._generate_fields_for_derived_field(field_name=DISPLAY_LABEL_ATTRIBUTE_NAME)

    def generate_fields_for_hfid(self) -> dict | None:
        """Generate a dictionary containing the list of fields that are required.

        to generate the hfid.

        If human_friendly_id is not defined, we return None which equal to everything.
        """
        return self._generate_fields_for_derived_field(field_name=HFID_ATTRIBUTE_NAME)

    def _generate_fields_for_derived_field(self, field_name: str) -> dict | None:
        paths = self.get_derived_field_paths(field_name=field_name)
        if paths is None:
            return None

        fields: dict[str, str | dict[str, None] | None] = {}
        for path in paths:
            fields.update(self.convert_path_to_graphql_fields(path=path))
        return fields or None

    def get_derived_field_paths(self, field_name: str) -> list[str] | None:
        """Return the schema paths a derived field is built from.

        This is the only place that decides the precedence between ``display_labels``, a plain
        ``display_label`` path, and a ``display_label`` template.

        ``None`` means the field has no path definition on this kind, so its value comes from
        somewhere other than a declared path.

        Raises:
            ValueError: When ``field_name`` is not a derived node property.

        """
        if field_name not in NODE_PROPERTY_ATTRIBUTES:
            raise ValueError(f"{field_name} is not a derived node property of {self.kind}")

        if field_name == HFID_ATTRIBUTE_NAME:
            return list(self.human_friendly_id) if self.human_friendly_id else None

        if self.display_labels:
            return list(self.display_labels)
        if not self.display_label:
            return None
        if "{{" in self.display_label:
            return list(InfrahubJinja2Template(template=self.display_label).get_variables())
        return [self.display_label]

    @field_validator("name")
    @classmethod
    def name_is_not_keyword(cls, value: str) -> str:
        if keyword.iskeyword(value):
            raise ValueError(f"Name can not be set to a reserved keyword '{value}' is not allowed.")

        return value

    def parse_schema_path(self, path: str, schema: SchemaBranch | None = None) -> SchemaAttributePath:
        schema_path = SchemaAttributePath()
        relationship_piece: str | None = None
        attribute_piece: str | None = None
        property_piece: str | None = None

        path_parts = path.split("__")
        if path_parts[0] in self.relationship_names:
            relationship_piece = path_parts[0]
            attribute_piece = path_parts[1] if len(path_parts) > 1 else None
            property_piece = path_parts[2] if len(path_parts) > 2 else None
        elif path_parts[0] in self.attribute_names:
            attribute_piece = path_parts[0]
            property_piece = path_parts[1] if len(path_parts) > 1 else None
        elif path_parts[0] == "parent" and schema:
            relationship_piece = path_parts[0]
            peer_schema_name = getattr(self, path_parts[0])
            schema_path.relationship_schema = RelationshipSchema(
                name="parent", peer=peer_schema_name, cardinality=RelationshipCardinality.ONE, optional=True
            )
            schema_path.related_schema = schema.get(name=peer_schema_name, duplicate=True)
            attribute_piece = path_parts[1] if len(path_parts) > 1 else None
            property_piece = path_parts[2] if len(path_parts) > 2 else None
        else:
            raise AttributePathParsingError(f"{path} is invalid on schema {self.kind}")

        max_parts = SCHEMA_RELATIONSHIP_PATH_MAX_SEGMENTS if relationship_piece else SCHEMA_ATTRIBUTE_PATH_MAX_SEGMENTS
        if len(path_parts) > max_parts:
            raise AttributePathParsingError(f"{path} has too many segments on schema {self.kind}")

        if relationship_piece and not schema:
            raise AttributePathParsingError("schema must be provided in order to check a path with a relationship")

        if relationship_piece and not schema_path.related_schema:
            relationship_schema = self.get_relationship(name=path_parts[0])
            schema_path.relationship_schema = relationship_schema
            schema_path.related_schema = schema.get(name=relationship_schema.peer, duplicate=True)

        if attribute_piece:
            schema_to_check = schema_path.related_schema or self
            if attribute_piece not in schema_to_check.attribute_names:
                raise AttributePathParsingError(f"{attribute_piece} is not a valid attribute of {schema_to_check.kind}")
            schema_path.attribute_schema = schema_to_check.get_attribute(name=attribute_piece)

            if property_piece:
                attr_class = schema_path.attribute_schema.get_class()
                if property_piece not in attr_class.get_allowed_property_in_path():
                    raise AttributePathParsingError(
                        f"{property_piece} is not a valid property of {schema_path.attribute_schema.name}"
                    )
                schema_path.attribute_property_name = property_piece

        return schema_path

    def get_unique_constraint_schema_attribute_paths(
        self,
        schema_branch: SchemaBranch,
    ) -> list[SchemaUniquenessConstraintPath]:
        if self.uniqueness_constraints is None:
            return []

        uniqueness_constraint_paths = []

        for uniqueness_path_group in self.uniqueness_constraints:
            attributes_paths = [
                self.parse_schema_path(path=uniqueness_path_part, schema=schema_branch)
                for uniqueness_path_part in uniqueness_path_group
            ]
            uniqueness_constraint_type = self.get_uniqueness_constraint_type(
                uniqueness_constraint=set(uniqueness_path_group), schema_branch=schema_branch
            )
            uniqueness_constraint_path = SchemaUniquenessConstraintPath(
                attributes_paths=attributes_paths, typ=uniqueness_constraint_type
            )
            uniqueness_constraint_paths.append(uniqueness_constraint_path)

        return uniqueness_constraint_paths

    def convert_hfid_to_uniqueness_constraint(self, schema_branch: SchemaBranch) -> list[str] | None:
        if self.human_friendly_id is None:
            return None

        uniqueness_constraint = []
        for item in self.human_friendly_id:
            schema_attribute_path = self.parse_schema_path(path=item, schema=schema_branch)
            if schema_attribute_path.is_type_attribute:
                uniqueness_constraint.append(item)
            elif schema_attribute_path.is_type_relationship:
                uniqueness_constraint.append(schema_attribute_path.relationship_schema.name)
        return uniqueness_constraint

    def get_uniqueness_constraint_type(
        self, uniqueness_constraint: set[str], schema_branch: SchemaBranch
    ) -> UniquenessConstraintType:
        hfid = self.convert_hfid_to_uniqueness_constraint(schema_branch=schema_branch)
        if hfid is None:
            return UniquenessConstraintType.STANDARD
        hfid_set = set(hfid)
        if uniqueness_constraint == hfid_set:
            return UniquenessConstraintType.HFID
        if uniqueness_constraint <= hfid_set:
            return UniquenessConstraintType.SUBSET_OF_HFID
        return UniquenessConstraintType.STANDARD

    def _update_schema_paths(
        self, schema_paths_list: list[str], field_name_update_map: dict[str, str], deleted_field_names: set[str]
    ) -> list[str]:
        """For each schema_path (eg name__value, device__name_value), update the field name or remove the path.

        Updates the field name if the current name is in field_name_update_map. Removes the path
        if the field name is in deleted_field_names.
        """
        updated_element_list = []
        for schema_path in schema_paths_list:
            current_field_name = schema_path_field_name(schema_path=schema_path)
            if current_field_name in deleted_field_names:
                continue
            new_field_name = field_name_update_map.get(current_field_name)
            if not new_field_name:
                updated_element_list.append(schema_path)
                continue
            updated_element_list.append(f"{new_field_name}{schema_path[len(current_field_name) :]}")
        return updated_element_list

    def handle_field_renames_and_deletes(self, other: BaseNodeSchema) -> None:
        properties_to_update = [
            self.uniqueness_constraints,
            self.human_friendly_id,
            self.display_labels,
            self.order_by,
            self.default_filter,
        ]
        if not any(p for p in properties_to_update):
            return

        deleted_names: set[str] = set()
        field_names_by_id = defaultdict(list)
        for field in self.attributes + self.relationships:
            if not field.id:
                continue
            field_names_by_id[field.id].append(field.name)
        for field in other.attributes + other.relationships:
            # identify fields deleted in the other schema
            if field.state is HashableModelState.ABSENT:
                deleted_names.add(field.name)
            if not field.id:
                continue
            if field.name not in field_names_by_id[field.id]:
                field_names_by_id[field.id].append(field.name)
        # identify fields renamed from this schema to the other schema
        renamed_field_name_map = {v[0]: v[-1] for v in field_names_by_id.values() if len(v) > 1}

        self.set_rewritten_paths(
            rewrite=self.rewrite_schema_paths(
                deleted_field_names=deleted_names, renamed_field_name_map=renamed_field_name_map
            )
        )

    def rewrite_schema_paths(
        self,
        deleted_field_names: set[str],
        renamed_field_name_map: dict[str, str],
        kept_properties: Collection[str] = (),
    ) -> SchemaPathRewrite:
        """Return the values that removing and renaming these fields gives the path properties not in `kept_properties`.

        A uniqueness constraint keeps the paths that remain, and is dropped when it loses every path or repeats an
        earlier constraint. `default_filter` becomes `None` when it names a removed field. The node is not changed.
        """
        if not deleted_field_names and not renamed_field_name_map:
            return SchemaPathRewrite(kind=self.kind)

        def paths_after(paths: list[str]) -> list[str]:
            return self._update_schema_paths(
                schema_paths_list=paths,
                field_name_update_map=renamed_field_name_map,
                deleted_field_names=deleted_field_names,
            )

        return SchemaPathRewrite(
            kind=self.kind,
            uniqueness_constraints=self._rewritten_uniqueness_constraints(paths_after=paths_after)
            if UNIQUENESS_CONSTRAINTS_PROPERTY not in kept_properties
            else None,
            human_friendly_id=self._rewritten_path_list(paths=self.human_friendly_id, paths_after=paths_after)
            if HUMAN_FRIENDLY_ID_PROPERTY not in kept_properties
            else None,
            display_labels=self._rewritten_path_list(paths=self.display_labels, paths_after=paths_after)
            if DISPLAY_LABELS_PROPERTY not in kept_properties
            else None,
            order_by=self._rewritten_path_list(paths=self.order_by, paths_after=paths_after)
            if ORDER_BY_PROPERTY not in kept_properties
            else None,
            default_filter=self._rewritten_default_filter(paths_after=paths_after)
            if DEFAULT_FILTER_PROPERTY not in kept_properties
            else None,
        )

    def set_rewritten_paths(self, rewrite: SchemaPathRewrite) -> None:
        """Write the values after a rewrite of the path properties, and leave the properties that it did not change."""
        if rewrite.uniqueness_constraints is not None:
            self.uniqueness_constraints = rewrite.uniqueness_constraints.after
        if rewrite.human_friendly_id is not None:
            self.human_friendly_id = rewrite.human_friendly_id.after
        if rewrite.display_labels is not None:
            self.display_labels = rewrite.display_labels.after
        if rewrite.order_by is not None:
            self.order_by = rewrite.order_by.after
        if rewrite.default_filter is not None:
            self.default_filter = rewrite.default_filter.after

    def _rewritten_uniqueness_constraints(
        self, paths_after: Callable[[list[str]], list[str]]
    ) -> UniquenessConstraintsChange | None:
        if not self.uniqueness_constraints:
            return None
        made_from_by_paths: dict[tuple[str, ...], list[list[str]]] = {}
        for constraint in self.uniqueness_constraints:
            if paths := paths_after(constraint):
                made_from_by_paths.setdefault(tuple(paths), []).append(constraint)
        rewritten = [
            RewrittenUniquenessConstraint(paths=list(paths), made_from=made_from)
            for paths, made_from in made_from_by_paths.items()
        ]
        if [constraint.paths for constraint in rewritten] == self.uniqueness_constraints:
            return None
        return UniquenessConstraintsChange(before=self.uniqueness_constraints, rewritten=rewritten)

    def _rewritten_path_list(
        self, paths: list[str] | None, paths_after: Callable[[list[str]], list[str]]
    ) -> SchemaPathListChange | None:
        if not paths:
            return None
        after = paths_after(paths)
        return None if after == paths else SchemaPathListChange(before=paths, after=after)

    def _rewritten_default_filter(self, paths_after: Callable[[list[str]], list[str]]) -> DefaultFilterChange | None:
        if not self.default_filter:
            return None
        rewritten = paths_after([self.default_filter])
        after = rewritten[0] if rewritten else None
        return None if after == self.default_filter else DefaultFilterChange(before=self.default_filter, after=after)

    @property
    def section_names(self) -> list[str]:
        return [section.name for section in self.sections]

    @property
    def local_sections(self) -> list[SectionSchema]:
        """Return the sections that the node declares itself, which are the ones stored and exported."""
        return [section for section in self.sections if not section.inherited and not section.builtin]

    def _declared_section_hashes(self) -> list[str]:
        return [section.get_hash() for section in self.sections if not section.builtin]

    def _get_updated_list_value(self, field_name: str, attr_local: list[Any], attr_other: list[Any]) -> list[Any]:
        if field_name == "sections":
            return self._merge_sections(local=attr_local, incoming=attr_other)
        return super()._get_updated_list_value(field_name=field_name, attr_local=attr_local, attr_other=attr_other)

    @staticmethod
    def _merge_sections(local: list[SectionSchema], incoming: list[SectionSchema]) -> list[SectionSchema]:
        """Merge the sections of a reload: the incoming order first, then the kept sections in their previous order."""
        kept = {section.name: section for section in local}
        merged: list[SectionSchema] = []
        for section in incoming:
            existing = kept.pop(section.name, None)
            if section.state == HashableModelState.ABSENT:
                continue
            merged.append(
                existing.update(section) if existing and not (existing.inherited or existing.builtin) else section
            )
        return [*merged, *kept.values()]

    def update(self, other: HashableModel) -> Self:
        # handle renamed/deleted field updates for schema properties here
        # so that they can still be overridden during the call to `update()` below
        if isinstance(other, BaseNodeSchema):
            self.handle_field_renames_and_deletes(other=other)

        # capture the values before they are overwritten for empty-string handling
        local_text_values = {field_name: getattr(self, field_name, None) for field_name in OPTIONAL_TEXT_FIELDS}

        super().update(other=other)

        # An empty string clears a field unless that field keeps it as a value
        for field_name, on_empty in OPTIONAL_TEXT_FIELDS.items():
            if on_empty is EmptyTextUpdate.IS_A_VALUE or getattr(other, field_name, None) != "":  # noqa: PLC1901
                continue
            local_value = local_text_values[field_name]
            # keep current local value if it's already None or ""
            setattr(self, field_name, local_value if local_value in {None, ""} else None)

        return self

    def _check_attr_in_uniqueness_constraint(self, attr: str) -> bool:
        """Return True if ``attr`` appears in any uniqueness constraint path."""
        if not self.uniqueness_constraints:
            return False
        for constraint_paths in self.uniqueness_constraints:
            for constraint_path in constraint_paths:
                if constraint_path.startswith(f"{attr}__") or constraint_path == attr:
                    return True
        return False

    def check_if_attr_supports_profiles(self, attribute_schema: AttributeSchema) -> bool:
        return attribute_schema.support_profiles and not self._check_attr_in_uniqueness_constraint(
            attr=attribute_schema.name
        )


@dataclass
class SchemaUniquenessConstraintPath:
    attributes_paths: list[SchemaAttributePath]
    typ: UniquenessConstraintType


class UniquenessConstraintType(Enum):
    HFID = "HFID"
    SUBSET_OF_HFID = "SUBSET_OF_HFID"
    STANDARD = "STANDARD"


@dataclass
class UniquenessConstraintViolation:
    nodes_ids: set[str]
    fields: list[str]
    typ: UniquenessConstraintType


@dataclass
class SchemaAttributePath:
    relationship_schema: RelationshipSchema | None = None
    related_schema: NodeSchema | GenericSchema | None = None
    attribute_schema: AttributeSchema | None = None
    attribute_property_name: str | None = None

    def __str__(self) -> str:
        return self.to_string()

    def to_string(self, field_name_override: str | None = None) -> str:
        str_path = ""
        if self.relationship_schema:
            str_path += field_name_override or self.relationship_schema.name
        if self.attribute_schema:
            if str_path:
                str_path += "__"
                attr_name = self.attribute_schema.name
            else:
                attr_name = field_name_override or self.attribute_schema.name
            str_path += attr_name
        if self.attribute_property_name:
            str_path += f"__{self.attribute_property_name}"
        return str_path

    @property
    def is_type_attribute(self) -> bool:
        return bool(self.attribute_schema and not self.related_schema and not self.relationship_schema)

    @property
    def is_type_relationship(self) -> bool:
        return bool(self.relationship_schema and self.related_schema)

    @property
    def has_property(self) -> bool:
        return bool(self.attribute_property_name)

    @property
    def field_name(self) -> str | None:
        if self.relationship_schema:
            return self.relationship_schema.name
        if self.attribute_schema:
            return self.attribute_schema.name
        return None

    @property
    def active_relationship_schema(self) -> RelationshipSchema:
        if self.relationship_schema:
            return self.relationship_schema
        raise AttributePathParsingError("A relation_schema was expected but not found")

    @property
    def active_attribute_schema(self) -> AttributeSchema:
        if self.attribute_schema:
            return self.attribute_schema
        raise AttributePathParsingError("An attribute_schema was expected but not found")

    @property
    def active_attribute_property_name(self) -> str:
        if self.attribute_property_name:
            return self.attribute_property_name
        raise AttributePathParsingError("An attribute_property_name was expected but not found")

    @property
    def attribute_path_as_str(self) -> str:
        return self.active_attribute_schema.name + "__" + self.active_attribute_property_name


@dataclass
class SchemaAttributePathValue(SchemaAttributePath):
    value: Any = None

    @classmethod
    def from_schema_attribute_path(
        cls, schema_attribute_path: SchemaAttributePath, value: Any
    ) -> SchemaAttributePathValue:
        return cls(**asdict(schema_attribute_path), value=value)


class AttributePathParsingError(Exception): ...
