from __future__ import annotations

import contextlib
import copy
import hashlib
import keyword
from collections import defaultdict
from functools import partial
from itertools import chain, combinations
from typing import TYPE_CHECKING, Any, Self, TypedDict

from infrahub_sdk.template.exceptions import JinjaTemplateError, JinjaTemplateOperationViolationError
from infrahub_sdk.template.filters import ExecutionContext
from infrahub_sdk.topological_sort import DependencyCycleExistsError, topological_sort
from infrahub_sdk.utils import compare_lists, deep_merge_dict, duplicates, intersection

from infrahub.computed_attribute.constants import VALID_KINDS as VALID_COMPUTED_ATTRIBUTE_KINDS
from infrahub.computed_attribute.jinja2 import InfrahubJinja2Template
from infrahub.core.constants import (
    DETAILS_SECTION_NAME,
    OBJECT_TEMPLATE_NAME_ATTR,
    OBJECT_TEMPLATE_RELATIONSHIP_NAME,
    PROFILE_NODE_RELATIONSHIP_IDENTIFIER,
    PROFILE_SECTION_LABEL,
    PROFILE_SECTION_NAME,
    PROFILE_SECTION_ORDER_WEIGHT,
    PROFILE_TEMPLATE_RELATIONSHIP_IDENTIFIER,
    PROFILES_RELATIONSHIP_NAME,
    RESERVED_ATTR_GEN_NAMES,
    RESERVED_ATTR_REL_NAMES,
    RESTRICTED_NAMESPACES,
    SUBTEMPLATE_EXCLUDED_KINDS,
    TEMPLATE_SECTION_LABEL,
    TEMPLATE_SECTION_NAME,
    TEMPLATE_SECTION_ORDER_WEIGHT,
    BranchSupportType,
    ComputedAttributeKind,
    HashableModelState,
    HierarchySide,
    InfrahubKind,
    RelationshipCardinality,
    RelationshipDeleteBehavior,
    RelationshipDirection,
    RelationshipKind,
    SchemaElementPathType,
    SchemaPathType,
)
from infrahub.core.migrations import MIGRATION_MAP
from infrahub.core.models import (
    HashableModelDiff,
    SchemaBranchHash,
    SchemaDiff,
    SchemaUpdateValidationResult,
)
from infrahub.core.schema import (
    AttributePathParsingError,
    AttributeSchema,
    BaseNodeSchema,
    GenericSchema,
    MainSchemaTypes,
    NodeSchema,
    ProfileSchema,
    RelationshipSchema,
    SchemaAttributePath,
    SchemaRoot,
    SectionSchema,
    TemplateSchema,
)
from infrahub.core.schema.attribute_parameters import (
    ListAttributeParameters,
    NumberPoolParameters,
    TextAttributeParameters,
)
from infrahub.core.schema.attribute_schema import get_attribute_schema_class_for_kind
from infrahub.core.schema.definitions.core import core_profile_schema_definition
from infrahub.core.schema.derivation import (
    SchemaDerivation,
    SchemaValueRef,
    attribute_unique_value,
    attribute_value,
    element_property_derivation,
    human_friendly_id_value,
    inherit_from_value,
    node_property_value,
    relationship_value,
    uniqueness_constraint_value,
)
from infrahub.core.schema.derived_kinds import get_object_template_kind, get_profile_kind
from infrahub.core.schema.path_rewrite_derivation import changed_fields_named_by, path_property_derivations
from infrahub.core.schema.schema_element import SchemaElementType, StoredSchemaElement
from infrahub.core.schema.section import build_details_section
from infrahub.core.schema_change.enums import SchemaOperationSection
from infrahub.core.schema_change.schema_elements import find_element
from infrahub.core.validators import CONSTRAINT_VALIDATOR_MAP
from infrahub.core.validators.schema_branch.display_label_validator import DisplayLabelValidator
from infrahub.core.validators.schema_branch.hierarchical_nodes_restricted_words_validator import (
    HierarchicalNodesRestrictedWords,
)
from infrahub.core.validators.schema_branch.number_pool_scope_validator import (
    DeclaredScopeValidator,
    scope_refusal_reason,
)
from infrahub.core.validators.schema_branch.section_validator import SectionReferenceValidator, SectionValidator
from infrahub.exceptions import SchemaNotFoundError, ValidationError
from infrahub.log import get_logger
from infrahub.types import ATTRIBUTE_TYPES
from infrahub.utils import format_label
from infrahub.visuals import select_color

from ... import config
from ..constants.schema import (
    CARDINALITY_PROPERTY,
    CHILDREN_PROPERTY,
    CHOICES_PROPERTY,
    DEFAULT_VALUE_PROPERTY,
    DEPRECATION_PROPERTY,
    GENERATE_TEMPLATE_PROPERTY,
    HIERARCHICAL_PROPERTY,
    HIERARCHY_PROPERTY,
    INHERIT_FROM_PROPERTY,
    MAX_COUNT_PROPERTY,
    MIN_COUNT_PROPERTY,
    OPTIONAL_PROPERTY,
    PARENT_CHILD_IDENTIFIER,
    PARENT_PROPERTY,
    PEER_PROPERTY,
    RESOURCE_POOL_REL_SUFFIX,
    SCHEMA_KIND_NAME_PROPERTIES,
    SCHEMA_KIND_NAMESPACE_PROPERTY,
)
from .constants import INTERNAL_SCHEMA_NODE_KINDS, SchemaNamespace
from .node_inheritance_handler import NodeInheritanceHandler
from .order_by import (
    ParsedAttributeOrderBy,
    ParsedRelationshipAttributeOrderBy,
    parse_order_by_entry,
    strip_order_direction_suffix,
)
from .schema_branch_computed import ComputedAttributes
from .schema_branch_display import DisplayLabels
from .schema_branch_hfid import HFIDs

if TYPE_CHECKING:
    from pydantic import JsonValue

    from infrahub.core.validators.schema_branch.interface import SchemaBranchValidator

log = get_logger()


def _removed_inherited_element_sources(
    paths: list[str], *, node: NodeSchema, attribute_names: list[str], relationship_names: list[str]
) -> tuple[SchemaValueRef, ...]:
    """Return the sources of a path property of a node whose value named these paths before the removal."""
    named = changed_fields_named_by(paths=paths, changed_field_names=[*attribute_names, *relationship_names])
    # A load deletes a removed element from its generic before processing, so the generic may no longer hold it.
    return (
        *(
            attribute_value(kind=generic_kind, attribute_name=attribute_name)
            for attribute_name in sorted(attribute_names)
            if attribute_name in named
            for generic_kind in node.inherit_from
        ),
        *(
            relationship_value(kind=generic_kind, relationship_name=relationship_name)
            for relationship_name in sorted(relationship_names)
            if relationship_name in named
            for generic_kind in node.inherit_from
        ),
        # The generic that the node stopped inheriting from is no longer in the list, so no entry names it.
        node_property_value(kind=node.kind, property_name=INHERIT_FROM_PROPERTY),
    )


def _removed_generic_still_inherited_error(generic_kind: str, kind: str) -> str:
    return (
        f"'{generic_kind}' has been removed but is still referenced in '{kind}.inherit_from'; keep it or remove the "
        "inherit_from reference"
    )


class SchemaBranchDict(TypedDict):
    name: str
    nodes: dict[str, NodeSchema]
    profiles: dict[str, ProfileSchema]
    generics: dict[str, GenericSchema]
    templates: dict[str, TemplateSchema]


profiles_rel_settings: dict[str, Any] = {
    "name": PROFILES_RELATIONSHIP_NAME,
    "identifier": PROFILE_NODE_RELATIONSHIP_IDENTIFIER,
    "peer": InfrahubKind.PROFILE,
    "kind": RelationshipKind.PROFILE,
    "cardinality": RelationshipCardinality.MANY,
    "branch": BranchSupportType.AWARE,
    "order_weight": 99_000,
}


class SchemaBranch:
    def __init__(
        self,
        cache: dict,
        name: str,
        data: dict[str, dict[str, str]] | None = None,
        computed_attributes: ComputedAttributes | None = None,
        display_labels: DisplayLabels | None = None,
        hfids: HFIDs | None = None,
        up_to_date_inheritance: dict[str, tuple[str, tuple[str, ...]]] | None = None,
    ) -> None:
        self._cache: dict[str, NodeSchema | GenericSchema] = cache
        self.name: str = name
        self.nodes: dict[str, str] = {}
        self.generics: dict[str, str] = {}
        self.profiles: dict[str, str] = {}
        self.templates: dict[str, str] = {}
        self.computed_attributes = computed_attributes or ComputedAttributes()
        self.display_labels = display_labels or DisplayLabels()
        self.hfids = hfids or HFIDs()
        # Per node kind, the hashes of the node and of its generics for which the node holds all it inherits.
        self._up_to_date_inheritance: dict[str, tuple[str, tuple[str, ...]]] = up_to_date_inheritance or {}

        if data:
            self.nodes = data.get("nodes", {})
            self.generics = data.get("generics", {})
            self.profiles = data.get("profiles", {})
            self.templates = data.get("templates", {})

        self.validators: list[SchemaBranchValidator] = [HierarchicalNodesRestrictedWords(), SectionValidator()]

    @classmethod
    def validate(cls, data: Any) -> Self:
        if isinstance(data, cls):
            return data
        if isinstance(data, dict):
            return cls.from_dict_schema_object(data=data)
        raise ValueError("must be a class or a dict")

    @property
    def node_names(self) -> list[str]:
        return list(self.nodes.keys())

    @property
    def generic_names(self) -> list[str]:
        return list(self.generics.keys())

    @property
    def generic_names_without_templates(self) -> list[str]:
        return [g for g in self.generic_names if not g.startswith("Template")]

    @property
    def node_and_generic_names(self) -> list[str]:
        return self.node_names + self.generic_names_without_templates

    @property
    def profile_names(self) -> list[str]:
        return list(self.profiles.keys())

    @property
    def template_names(self) -> list[str]:
        return list(self.templates.keys())

    def get_all_kind_id_map(self, nodes_and_generics_only: bool = False) -> dict[str, str | None]:
        kind_id_map = {}
        if nodes_and_generics_only:
            names = self.node_and_generic_names
        else:
            names = self.all_names
        for name in names:
            if name == InfrahubKind.NODE:
                continue
            item = self.get(name=name, duplicate=False)
            kind_id_map[name] = item.id
        return kind_id_map

    @property
    def all_names(self) -> list[str]:
        return self.node_names + self.generic_names + self.profile_names + self.template_names

    def get_object_kinds_different_from(self, other: SchemaBranch) -> list[str]:
        """Return the node, profile and template kinds whose schema is missing from or different in ``other``."""
        return sorted(
            kind
            for own_hashes, other_hashes in (
                (self.nodes, other.nodes),
                (self.profiles, other.profiles),
                (self.templates, other.templates),
            )
            for kind, schema_hash in own_hashes.items()
            if other_hashes.get(kind) != schema_hash
        )

    def get_hash(self) -> str:
        """Calculate the hash for this objects based on the content of nodes and generics.

        Since the object themselves are considered immutable we just need to use the hash from each object to calculate the global hash.
        """
        md5hash = hashlib.md5(usedforsecurity=False)
        for key, value in sorted(tuple(self.nodes.items()) + tuple(self.generics.items())):
            md5hash.update(str(key).encode())
            md5hash.update(str(value).encode())

        return md5hash.hexdigest()

    def get_hash_full(self) -> SchemaBranchHash:
        return SchemaBranchHash(main=self.get_hash(), nodes=self.nodes, generics=self.generics)

    def to_dict(self) -> dict[str, Any]:
        return {"nodes": self.nodes, "generics": self.generics, "profiles": self.profiles, "templates": self.templates}

    def to_dict_schema_object(self, duplicate: bool = False) -> SchemaBranchDict:
        return {
            "name": self.name,
            "nodes": {name: self.get_node(name, duplicate=duplicate) for name in self.nodes},
            "profiles": {name: self.get_profile(name, duplicate=duplicate) for name in self.profiles},
            "generics": {name: self.get_generic(name, duplicate=duplicate) for name in self.generics},
            "templates": {name: self.get_template(name, duplicate=duplicate) for name in self.templates},
        }

    def to_dict_api_schema_object(self) -> dict[str, list[dict]]:
        return {
            "nodes": [self.get(name, duplicate=False).model_dump() for name in self.nodes],
            "profiles": [self.get(name, duplicate=False).model_dump() for name in self.profiles],
            "generics": [self.get(name, duplicate=False).model_dump() for name in self.generics],
            "templates": [self.get(name, duplicate=False).model_dump() for name in self.templates],
        }

    @classmethod
    def from_dict_schema_object(cls, data: dict) -> Self:
        type_mapping = {
            "nodes": NodeSchema,
            "generics": GenericSchema,
            "profiles": ProfileSchema,
            "templates": TemplateSchema,
        }

        cache: dict[str, MainSchemaTypes] = {}
        nodes: dict[str, dict[str, str]] = {"nodes": {}, "generics": {}, "profiles": {}, "templates": {}}

        for node_type, node_class in type_mapping.items():
            for node_name, node_data in data[node_type].items():
                node: MainSchemaTypes = node_class(**node_data)
                node_hash = node.get_hash()
                nodes[node_type][node_name] = node_hash

                cache[node_hash] = node

        return cls(cache=cache, data=nodes, name=data["name"])

    def diff(self, other: SchemaBranch) -> SchemaDiff:
        # Identify the nodes or generics that have been added or removed
        local_kind_id_map = self.get_all_kind_id_map(nodes_and_generics_only=True)
        other_kind_id_map = other.get_all_kind_id_map(nodes_and_generics_only=True)
        clean_local_ids = [id for id in local_kind_id_map.values() if id is not None]
        clean_other_ids = [id for id in other_kind_id_map.values() if id is not None]
        shared_ids = intersection(list1=clean_local_ids, list2=clean_other_ids)

        local_keys = [kind for kind, id in local_kind_id_map.items() if id not in shared_ids]
        other_keys = [kind for kind, id in other_kind_id_map.items() if id not in shared_ids]

        present_both, present_local_only, present_other_only = compare_lists(list1=local_keys, list2=other_keys)

        added_elements = {element: HashableModelDiff() for element in present_other_only}
        removed_elements = {element: HashableModelDiff() for element in present_local_only}
        schema_diff = SchemaDiff(added=added_elements, removed=removed_elements)

        # Process of the one that have been updated to identify the list of impacted fields
        for key in present_both:
            if self._stores_same_hash(other=other, local_key=key, other_key=key):
                continue
            diff_node = self._diff_node_or_generic(other_schema_branch=other, local_key=key, other_key=key)
            if diff_node.has_diff:
                schema_diff.changed[key] = diff_node

        reversed_map_local: dict[str | None, str] = {v: k for k, v in local_kind_id_map.items()}
        reversed_map_other: dict[str | None, str] = {v: k for k, v in other_kind_id_map.items()}

        for shared_id in shared_ids:
            local_key = reversed_map_local[shared_id]
            other_key = reversed_map_other[shared_id]
            if other.get(name=other_key, duplicate=False).state == HashableModelState.ABSENT:
                schema_diff.removed[other_key] = None
                continue
            if self._stores_same_hash(other=other, local_key=local_key, other_key=other_key):
                continue
            diff_node = self._diff_node_or_generic(other_schema_branch=other, local_key=local_key, other_key=other_key)
            if diff_node.has_diff:
                schema_diff.changed[other_key] = diff_node

        return schema_diff

    def _stores_same_hash(self, other: SchemaBranch, local_key: str, other_key: str) -> bool:
        # The hash covers every field the diff compares, so the same stored hash means an empty diff.
        local_hash = self.nodes.get(local_key) or self.generics.get(local_key)
        other_hash = other.nodes.get(other_key) or other.generics.get(other_key)
        return local_hash is not None and local_hash == other_hash

    def _diff_node_or_generic(
        self, other_schema_branch: SchemaBranch, local_key: str, other_key: str
    ) -> HashableModelDiff:
        """Diff two schemas across branches, dispatching to the matching concrete subclass.

        Callers must ensure both keys reference either nodes or generics (not profiles or templates).
        """
        if local_key in self.nodes:
            local_node = self.get_node(name=local_key, duplicate=False)
            other_node = other_schema_branch.get_node(name=other_key, duplicate=False)
            return other_node.diff(other=local_node)
        local_generic = self.get_generic(name=local_key, duplicate=False)
        other_generic = other_schema_branch.get_generic(name=other_key, duplicate=False)
        return other_generic.diff(other=local_generic)

    def update(self, schema: SchemaBranch) -> None:
        """Update another SchemaBranch into this one."""
        local_kinds = self.all_names
        other_kinds = schema.all_names

        in_both, _, other_only = compare_lists(list1=local_kinds, list2=other_kinds)

        for item_kind in in_both:
            other_item = schema.get(name=item_kind)
            new_item = self.get(name=item_kind)
            new_item.update(other_item)
            self.set(name=item_kind, schema=new_item)

        for item_kind in other_only:
            other_item = schema.get(name=item_kind)
            self.set(name=item_kind, schema=other_item)

    def validate_node_deletions(self, diff: SchemaDiff) -> None:
        """Given a diff, check if a deleted node is still used in relationships or inherit_from of other nodes.

        Raises:
            ValueError: When a removed schema is still referenced by another node's relationship peer or inherit_from.

        """
        removed_schema_names = set(diff.removed.keys())
        for name in self.all_names:
            if name in removed_schema_names:
                continue
            node = self.get(name=name, duplicate=False)
            for relationship in node.relationships:
                if relationship.peer in removed_schema_names:
                    raise ValueError(
                        f"'{relationship.peer}' has been removed but is still referenced in '{name}.{relationship.name}'; keep it or delete the "
                        "relationship"
                    )
            if isinstance(node, (NodeSchema, ProfileSchema, TemplateSchema)):
                for generic_kind in node.inherit_from or []:
                    if generic_kind in removed_schema_names:
                        raise ValueError(_removed_generic_still_inherited_error(generic_kind=generic_kind, kind=name))

    def validate_update(
        self, other: SchemaBranch, diff: SchemaDiff, enforce_update_support: bool = True
    ) -> SchemaUpdateValidationResult:
        result = SchemaUpdateValidationResult.init(
            diff=diff, schema=other, enforce_update_support=enforce_update_support
        )
        result.validate_all(migration_map=MIGRATION_MAP, validator_map=CONSTRAINT_VALIDATOR_MAP)
        return result

    def duplicate(self, name: str | None = None) -> SchemaBranch:
        """Duplicate the current object but conserve the same cache."""
        return self.__class__(
            name=name if name is not None else self.name,
            data=copy.deepcopy(self.to_dict()),
            cache=self._cache,
            computed_attributes=self.computed_attributes.duplicate(),
            display_labels=self.display_labels.duplicate(),
            hfids=self.hfids.duplicate(),
            up_to_date_inheritance=dict(self._up_to_date_inheritance),
        )

    def duplicate_with_own_cache(self, name: str) -> SchemaBranch:
        """Duplicate the current object with a cache of its own, so loading into the copy never grows this cache."""
        return self.__class__(
            name=name,
            data=copy.deepcopy(self.to_dict()),
            cache=dict(self._cache),
            computed_attributes=self.computed_attributes.duplicate(),
            display_labels=self.display_labels.duplicate(),
            hfids=self.hfids.duplicate(),
            up_to_date_inheritance=dict(self._up_to_date_inheritance),
        )

    def purge_unused_cache_entries(self) -> None:
        """Delete from the node cache every node schema that no kind of this schema uses.

        Only for a schema whose node cache no other schema shares, because a shared cache also holds the node schemas
        of other branches.
        """
        used_hashes = {*self.nodes.values(), *self.generics.values(), *self.profiles.values(), *self.templates.values()}
        for schema_hash in list(self._cache):
            if schema_hash not in used_hashes:
                del self._cache[schema_hash]

    def set(self, name: str, schema: MainSchemaTypes) -> str:
        """Store a NodeSchema or GenericSchema associated with a specific name.

        The object will be stored in the internal cache based on its hash value.
        If a schema with the same name already exist, it will be replaced
        """
        schema_hash = schema.get_hash()
        if schema_hash not in self._cache:
            self._cache[schema_hash] = schema
        else:
            # The hash leaves out the ID of the generic's attribute that an inherited attribute comes from.
            linked_schema = self._with_missing_source_attribute_ids(
                cached_schema=self._cache[schema_hash], schema=schema
            )
            if linked_schema is not None:
                self._cache[schema_hash] = linked_schema

        if "Node" in schema.__class__.__name__:
            self.nodes[name] = schema_hash
        elif "Generic" in schema.__class__.__name__:
            self.generics[name] = schema_hash
        elif "Profile" in schema.__class__.__name__:
            self.profiles[name] = schema_hash
        elif "Template" in schema.__class__.__name__:
            self.templates[name] = schema_hash

        return schema_hash

    def _with_missing_source_attribute_ids(
        self, cached_schema: MainSchemaTypes, schema: MainSchemaTypes
    ) -> MainSchemaTypes | None:
        """Return a copy of the cached schema with the links of inherited attributes that only the schema holds.

        A link is the ID of the generic's attribute that an inherited attribute comes from. Returns None when the
        cached schema lacks no link that the schema holds.
        """
        if cached_schema is schema:
            return None
        source_attribute_ids = {
            attribute.name: attribute.source_attribute_id
            for attribute in schema.attributes
            if attribute.inherited and attribute.source_attribute_id is not None
        }
        if not source_attribute_ids:
            return None
        unlinked_attribute_names = {
            attribute.name
            for attribute in cached_schema.attributes
            if attribute.inherited and attribute.source_attribute_id is None and attribute.name in source_attribute_ids
        }
        if not unlinked_attribute_names:
            return None

        linked_schema = cached_schema.duplicate()
        for attribute in linked_schema.attributes:
            if attribute.inherited and attribute.name in unlinked_attribute_names:
                attribute.source_attribute_id = source_attribute_ids[attribute.name]
        return linked_schema

    def get(self, name: str, duplicate: bool = True) -> MainSchemaTypes:
        """Access a specific NodeSchema or GenericSchema, defined by its kind.

        To ensure that no-one will ever change an object in the cache,
        by default the function always returns a copy of the object, not the object itself

        If duplicate is set to false, the real object will be returned.

        Raises:
            SchemaNotFoundError: When no schema with the given name is registered on this branch.
            ValueError: When the schema entry references a hash that is missing from the cache.

        """
        key = None
        if name in self.nodes:
            key = self.nodes[name]
        elif name in self.generics:
            key = self.generics[name]
        elif name in self.profiles:
            key = self.profiles[name]
        elif name in self.templates:
            key = self.templates[name]

        if not key:
            raise SchemaNotFoundError(
                branch_name=self.name, identifier=name, message=f"Unable to find the schema {name!r} in the registry"
            )

        schema: MainSchemaTypes | None = None
        with contextlib.suppress(KeyError):
            schema = self._cache[key]

        if not schema:
            raise ValueError(f"Schema {name!r} on branch {self.name} has incorrect hash: {key!r}")

        if duplicate:
            return schema.duplicate()
        return schema

    def get_node(self, name: str, duplicate: bool = True) -> NodeSchema:
        """Access a specific NodeSchema, defined by its kind.

        Raises:
            ValueError: When the schema with the given name is not a NodeSchema.

        """
        item = self.get(name=name, duplicate=duplicate)
        if not isinstance(item, NodeSchema):
            raise ValueError(f"{name!r} is not of type NodeSchema")
        return item

    def get_generic(self, name: str, duplicate: bool = True) -> GenericSchema:
        """Access a specific GenericSchema, defined by its kind.

        Raises:
            ValueError: When the schema with the given name is not a GenericSchema.

        """
        item = self.get(name=name, duplicate=duplicate)
        if not isinstance(item, GenericSchema):
            raise ValueError(f"{name!r} is not of type GenericSchema")
        return item

    def get_profile(self, name: str, duplicate: bool = True) -> ProfileSchema:
        """Access a specific ProfileSchema, defined by its kind.

        Raises:
            ValueError: When the schema with the given name is not a ProfileSchema.

        """
        item = self.get(name=name, duplicate=duplicate)
        if not isinstance(item, ProfileSchema):
            raise ValueError(f"{name!r} is not of type ProfileSchema")
        return item

    def get_template(self, name: str, duplicate: bool = True) -> TemplateSchema:
        """Access a specific TemplateSchema, defined by its kind.

        Raises:
            ValueError: When the schema with the given name is not a TemplateSchema.

        """
        item = self.get(name=name, duplicate=duplicate)
        if not isinstance(item, TemplateSchema):
            raise ValueError(f"{name!r} is not of type TemplateSchema")
        return item

    def get_node_or_generic_schema(self, name: str, duplicate: bool = True) -> NodeSchema | GenericSchema:
        """Access a specific NodeSchema or GenericSchema, defined by its kind.

        Raises:
            ValueError: When the schema with the given name is neither a NodeSchema nor a GenericSchema.

        """
        item = self.get(name=name, duplicate=duplicate)
        if not isinstance(item, NodeSchema | GenericSchema):
            raise ValueError(f"{name!r} is not of type NodeSchema or GenericSchema")
        return item

    def delete(self, name: str) -> None:
        if name in self.nodes:
            del self.nodes[name]
            self._delete_generated_kinds(node_kind=name)
        elif name in self.generics:
            del self.generics[name]
            self._delete_generated_kinds(node_kind=name)
        elif name in self.profiles:
            del self.profiles[name]
        elif name in self.templates:
            del self.templates[name]
        else:
            raise SchemaNotFoundError(
                branch_name=self.name, identifier=name, message=f"Unable to find the schema {name!r} in the registry"
            )

    def _delete_generated_kinds(self, node_kind: str) -> None:
        """Generated profile and template schemas must not outlive the node they derive from."""
        profile_kind = self._get_profile_kind(node_kind=node_kind)
        if profile_kind in self.profiles:
            del self.profiles[profile_kind]

        template_kind = self._get_object_template_kind(node_kind=node_kind)
        if template_kind in self.templates:
            del self.templates[template_kind]
        elif template_kind in self.generics:
            # The object template generated for a generic is itself a generic
            del self.generics[template_kind]

    def get_by_id(self, id: str, duplicate: bool = True) -> MainSchemaTypes:
        if (node := self._find_by_id(id=id, names=self.all_names, duplicate=duplicate)) is not None:
            return node
        raise SchemaNotFoundError(
            branch_name=self.name,
            identifier=id,
            message=f"Unable to find the schema with the id {id!r} in the registry",
        )

    def get_schema_element_ids(self) -> dict[str, StoredSchemaElement]:
        """Map the stored ID of every node, generic and non-inherited attribute or relationship to what it is."""
        element_ids: dict[str, StoredSchemaElement] = {}
        for schemas, element_type in ((self.nodes, SchemaElementType.NODE), (self.generics, SchemaElementType.GENERIC)):
            for kind in schemas:
                schema = self.get(name=kind, duplicate=False)
                if schema.id is not None:
                    element_ids[schema.id] = StoredSchemaElement(element_type=element_type, kind=kind)
                for attribute in schema.local_attributes:
                    if attribute.id is not None:
                        element_ids[attribute.id] = StoredSchemaElement(
                            element_type=SchemaElementType.ATTRIBUTE, kind=kind, field_name=attribute.name
                        )
                for relationship in schema.local_relationships:
                    if relationship.id is not None:
                        element_ids[relationship.id] = StoredSchemaElement(
                            element_type=SchemaElementType.RELATIONSHIP, kind=kind, field_name=relationship.name
                        )
        return element_ids

    def get_by_any_id(self, id: str) -> MainSchemaTypes:
        for name in self.all_names:
            node = self.get(name=name, duplicate=False)
            if node.id == id:
                return node

            # search in the attributes and the relationships
            try:
                node.get_attribute_by_id(id=id)
                return node

            except ValueError:
                pass

            try:
                node.get_relationship_by_id(id=id)
                return node
            except ValueError:
                pass

        raise SchemaNotFoundError(
            branch_name=self.name,
            identifier=id,
            message=f"Unable to find the schema with the id {id!r} or with an attribute or a relationship with this id",
        )

    def has(self, name: str) -> bool:
        try:
            self.get(name=name, duplicate=False)
            return True
        except SchemaNotFoundError:
            return False

    def has_node_or_generic(
        self, name: str, section: SchemaOperationSection | None = None, field_name: str | None = None
    ) -> bool:
        """Return whether the schema holds this node or generic, and its attribute or relationship when `section` and `field_name` are given."""
        if name not in self.nodes and name not in self.generics:
            return False
        if section is None or field_name is None:
            return True
        return find_element(node=self.get(name=name, duplicate=False), section=section, name=field_name) is not None

    def get_node_or_generic_by_id_or_none(self, id: str, duplicate: bool = True) -> NodeSchema | GenericSchema | None:
        """Return the node or the generic, other than a template, that has this ID, or `None` when the schema holds none."""
        node = self._find_by_id(id=id, names=self.node_and_generic_names, duplicate=duplicate)
        return node if isinstance(node, NodeSchema | GenericSchema) else None

    def _find_by_id(self, id: str, names: list[str], duplicate: bool) -> MainSchemaTypes | None:
        for name in names:
            if self.get(name=name, duplicate=False).id == id:
                return self.get(name=name, duplicate=duplicate)
        return None

    def get_kinds_inheriting(self, name: str) -> list[str]:
        """Return the kinds that inherit from this generic, empty when the schema holds no generic of this name."""
        if name not in self.generics:
            return []
        return list(self.get_generic(name=name, duplicate=False).used_by)

    def get_node_or_generic_definition(
        self, name: str, section: SchemaOperationSection | None = None, field_name: str | None = None
    ) -> dict[str, JsonValue]:
        """Return the processed definition of a node or a generic, or of its attribute or relationship, empty when the schema does not hold it.

        Each attribute in the definition of a kind has the parameters of its own kind, as a schema read from the
        database holds them: a schema in memory keeps the parameters of the first kind of an attribute whose kind was
        changed.
        """
        if not self.has_node_or_generic(name=name):
            return {}
        node = self.get(name=name, duplicate=False)
        if section is None or field_name is None:
            definition: dict[str, JsonValue] = node.model_dump(mode="json")
            definition[SchemaOperationSection.ATTRIBUTES.value] = [
                get_attribute_schema_class_for_kind(kind=attribute.kind)
                .model_validate(attribute.model_dump())
                .model_dump(mode="json")
                for attribute in node.attributes
            ]
            return definition
        element = find_element(node=node, section=section, name=field_name)
        if element is None:
            return {}
        return element.model_dump(mode="json")

    def get_dependent_kinds(self, name: str) -> frozenset[str]:
        """Return the kinds whose vertices hold the data of a kind: the kind, the kinds that inherit from it, and their profile and template kinds."""
        if not self.has(name=name):
            return frozenset()
        node_kinds = [name, *self.get_kinds_inheriting(name=name)]
        return frozenset(
            kind
            for node_kind in node_kinds
            for kind in (
                node_kind,
                get_profile_kind(node_kind=node_kind),
                get_object_template_kind(node_kind=node_kind),
            )
        )

    def get_all(self, include_internal: bool = False, duplicate: bool = True) -> dict[str, MainSchemaTypes]:
        """Retrieve everything in a single dictionary."""
        return {
            name: self.get(name=name, duplicate=duplicate)
            for name in self.all_names
            if include_internal or name not in INTERNAL_SCHEMA_NODE_KINDS
        }

    def get_namespaces(self, include_internal: bool = False) -> list[SchemaNamespace]:
        all_schemas = self.get_all(include_internal=include_internal, duplicate=False)
        namespaces: dict[str, SchemaNamespace] = {}
        for schema in all_schemas.values():
            if schema.namespace in namespaces:
                continue
            namespaces[schema.namespace] = SchemaNamespace(
                name=schema.namespace, user_editable=schema.namespace not in RESTRICTED_NAMESPACES
            )

        return list(namespaces.values())

    def get_schemas_for_namespaces(
        self, namespaces: list[str] | None = None, include_internal: bool = False
    ) -> list[MainSchemaTypes]:
        """Retrive everything in a single dictionary."""
        all_schemas = self.get_all(include_internal=include_internal, duplicate=False)
        if namespaces:
            return [schema for schema in all_schemas.values() if schema.namespace in namespaces]
        return list(all_schemas.values())

    def get_schemas_by_rel_identifier(self, identifier: str) -> list[MainSchemaTypes]:
        nodes: list[MainSchemaTypes] = []
        for node_name in list(self.nodes.keys()) + list(self.generics.keys()):
            node = self.get(name=node_name, duplicate=False)
            rel = node.get_relationship_by_identifier(id=identifier, raise_on_error=False)
            if rel:
                nodes.append(self.get(name=node_name, duplicate=True))
        return nodes

    def generate_fields_for_display_label(self, name: str) -> dict | None:
        node = self.get(name=name, duplicate=False)
        if isinstance(node, NodeSchema | ProfileSchema | TemplateSchema):
            return node.generate_fields_for_display_label()

        fields: dict[str, str | dict[str, None] | None] = {}
        if isinstance(node, GenericSchema):
            for child_node_name in node.used_by:
                child_node = self.get(name=child_node_name, duplicate=False)
                resp = child_node.generate_fields_for_display_label()
                if not resp:
                    continue
                fields = deep_merge_dict(dicta=fields, dictb=resp)

        return fields or None

    def _attr_needs_legacy_param_reconciliation(self, attr: AttributeSchema) -> bool:
        """Check if an attribute needs reconciliation between deprecated fields and parameters.

        Supports Text/TextArea attributes (regex, min_length, max_length) and List attributes (regex).
        """
        if isinstance(attr.parameters, TextAttributeParameters):
            return (
                attr.regex != attr.parameters.regex
                or attr.min_length != attr.parameters.min_length
                or attr.max_length != attr.parameters.max_length
            )
        if isinstance(attr.parameters, ListAttributeParameters):
            return attr.regex != attr.parameters.regex
        return False

    def _reconcile_legacy_attr_params(self, attr: AttributeSchema) -> None:
        """Reconcile an attribute's deprecated fields with parameters.

        Parameters take precedence over deprecated top-level fields when both are set.
        Supports Text/TextArea attributes (regex, min_length, max_length) and List attributes (regex).
        """
        if isinstance(attr.parameters, (TextAttributeParameters, ListAttributeParameters)):
            # Sync regex: parameters takes precedence
            if attr.parameters.regex is not None:
                attr.regex = attr.parameters.regex
            elif attr.regex is not None:
                attr.parameters.regex = attr.regex

        if isinstance(attr.parameters, TextAttributeParameters):
            # Sync min_length: parameters takes precedence
            if attr.parameters.min_length is not None:
                attr.min_length = attr.parameters.min_length
            elif attr.min_length is not None:
                attr.parameters.min_length = attr.min_length

            # Sync max_length: parameters takes precedence
            if attr.parameters.max_length is not None:
                attr.max_length = attr.parameters.max_length
            elif attr.max_length is not None:
                attr.parameters.max_length = attr.max_length

    def _reconcile_legacy_attribute_parameters(self, schema: SchemaRoot | None = None) -> None:
        """Reconcile deprecated fields and parameters for attributes with legacy parameter support.

        This handles the transition of validation parameters (regex, min_length, max_length)
        from top-level attribute fields to the nested parameters object. Supports Text/TextArea
        and List attributes.

        Args:
            schema: If provided, reconcile incoming schema data before merging.
                   If None, reconcile already-loaded schemas (e.g., from database).

        """
        if schema:
            # Incoming schema: modify in place
            for item in schema.nodes + schema.generics:
                for attr in item.attributes:
                    self._reconcile_legacy_attr_params(attr)
            return

        # Loaded schemas: need to duplicate before modifying
        for name in self.all_names:
            node = self.get(name=name, duplicate=False)

            if not any(self._attr_needs_legacy_param_reconciliation(attr) for attr in node.attributes):
                continue

            node = node.duplicate()
            for attr in node.attributes:
                self._reconcile_legacy_attr_params(attr)
            self.set(name=name, schema=node)

    def load_schema(self, schema: SchemaRoot) -> None:
        """Load a SchemaRoot object and store all NodeSchema or GenericSchema.

        In the current implementation, if a schema object present in the SchemaRoot already exist, it will be overwritten.

        Raises:
            ValidationError: When an incoming schema kind conflicts with an existing schema of a different node/generic type.

        """
        # Reconcile deprecated attribute parameters before merging
        self._reconcile_legacy_attribute_parameters(schema)

        for item in schema.nodes + schema.generics:
            try:
                if item.id:
                    new_item = self.get_by_id(id=item.id)
                    if new_item.kind != item.kind:
                        self.delete(name=new_item.kind)
                else:
                    new_item = self.get(name=item.kind)

                if (new_item.is_node_schema and not item.is_node_schema) or (
                    new_item.is_generic_schema and not item.is_generic_schema
                ):
                    current_node_type = "Node" if new_item.is_node_schema else "Generic"
                    raise ValidationError(
                        f"{item.kind} already exist in the schema as a {current_node_type}. Either rename it or delete the existing one."
                    )
                new_item.update(item)
                self.set(name=item.kind, schema=new_item)
            except SchemaNotFoundError:
                self.set(name=item.kind, schema=item)

        for node_extension in schema.extensions.nodes:
            new_item = self.get(name=node_extension.kind)
            new_item.update(node_extension)
            self.set(name=node_extension.kind, schema=new_item)

    def process(
        self,
        validate_schema: bool = True,
        default_branch_schema: SchemaBranch | None = None,
        accept_unknown_sections: bool = False,
    ) -> list[SchemaDerivation]:
        """Prepare the schema and validate it unless told otherwise, and return the values that the steps derived.

        A newly declared allocation scope resolves against the default branch's schema when it is given, and on this
        schema alone otherwise. With `accept_unknown_sections`, a field that references a section its kind does not
        declare is kept rather than refused. The records are in the order the steps ran.
        """
        derivations = self.process_pre_validation()
        if validate_schema:
            derivations.extend(
                self.process_validate(
                    default_branch_schema=default_branch_schema, accept_unknown_sections=accept_unknown_sections
                )
            )
        derivations.extend(self.process_post_validation())
        return derivations

    def process_pre_validation(self) -> list[SchemaDerivation]:
        self.process_nodes_state()
        self.process_attributes_state()
        self.process_dropdown_choices_state()
        self.process_relationships_state()
        self.process_sections_state()
        self.generate_identifiers()
        derivations = self.process_default_values()
        derivations.extend(self.process_deprecations())
        self._reconcile_legacy_attribute_parameters()
        derivations.extend(self.process_cardinality_counts())

        # Finalize HFID-derived state on generics before inheritance copies it to nodes;
        # scoped to generics because node HFIDs may reference not-yet-inherited attributes.
        generic_kinds = list(self.generic_names_without_templates)
        derivations.extend(self.process_human_friendly_id(kinds=generic_kinds, raise_parsing_errors=False))
        derivations.extend(self.sync_uniqueness_constraints_and_unique_attributes(kinds=generic_kinds))

        derivations.extend(self.process_inheritance())
        derivations.extend(self.process_hierarchy())
        self.process_branch_support()

        # Re-run on nodes (and generics, no-op) now that they have inherited
        # attributes, HFIDs, and uniqueness_constraints from their generics.
        derivations.extend(self.process_human_friendly_id(raise_parsing_errors=False))
        derivations.extend(self.sync_uniqueness_constraints_and_unique_attributes())
        # set labels to be passed to generated Profiles and Templates
        self.process_labels()
        # set weights to be passed to generated Profiles and Templates
        self.generate_weight()

        derivations.extend(self.manage_object_template_schemas())
        derivations.extend(self.manage_object_template_relationships())
        self.manage_profile_schemas()
        self.manage_profile_relationships()
        derivations.extend(self.add_hierarchy_generic())
        derivations.extend(self.add_hierarchy_node())
        self.add_details_sections()

        # profile and template management can add schemas (such as CoreProfile)
        # leaving some of their attributes unresolved
        self._reconcile_legacy_attribute_parameters()
        self.process_branch_support()
        return derivations

    def process_validate(
        self, default_branch_schema: SchemaBranch | None = None, accept_unknown_sections: bool = False
    ) -> list[SchemaDerivation]:
        for validator in self.validators:
            validator.check(schema_branch=self)
        if not accept_unknown_sections:
            SectionReferenceValidator().check(schema_branch=self)

        self.validate_names()
        self.validate_python_keywords()
        self.validate_kinds()
        self.validate_restricted_namespaces_from_generic()
        self.validate_computed_attributes()
        self.validate_attribute_parameters(default_branch_schema=default_branch_schema)
        self.validate_default_values()
        self.validate_count_against_cardinality()
        self.validate_identifiers()
        derivations = self.sync_uniqueness_constraints_and_unique_attributes()
        self.validate_uniqueness_constraints()
        # Cant move DisplayLabelValidator into the validators yet as the validation sequence would be broken
        # validate_uniqueness_constraints needs to run before display label validation
        DisplayLabelValidator().check(schema_branch=self)
        self.validate_order_by()
        self.validate_default_filters()
        self.validate_parent_component()
        self.validate_human_friendly_id()
        self.validate_required_relationships()
        self.validate_inherited_relationships_fields()
        return derivations

    def process_post_validation(self) -> list[SchemaDerivation]:
        derivations = self.cleanup_inherited_elements()
        self.add_groups()
        self.generate_weight()
        self.process_labels()
        derivations.extend(self.process_dropdowns())
        self.process_relationships()
        derivations.extend(self.process_human_friendly_id())
        self.register_human_friendly_id()
        return derivations

    def _generate_identifier_string(self, node_kind: str, peer_kind: str) -> str:
        return "__".join(sorted([node_kind, peer_kind])).lower()

    def generate_identifiers(self) -> None:
        """Generate the identifier for all relationships if it's not already present."""
        for name in self.all_names:
            node = self.get(name=name, duplicate=False)
            rels_missing_identifier = [rel.name for rel in node.relationships if rel.identifier is None]
            if not rels_missing_identifier:
                continue

            node = node.duplicate()
            for rel in node.relationships:
                if rel.identifier:
                    continue
                rel.identifier = self._generate_identifier_string(node.kind, rel.peer)
            self.set(name=name, schema=node)

    def validate_identifiers(self) -> None:
        """Validate that all relationships have a unique identifier for a given model.

        Raises:
            ValueError: When relationships sharing an identifier have invalid direction combinations or peer mismatches.

        """
        # Organize all the relationships per identifier and node
        rels_per_identifier: dict[str, dict[str, list[RelationshipSchema]]] = defaultdict(lambda: defaultdict(list))
        for name in self.all_names:
            node = self.get(name=name, duplicate=False)

            for rel in node.relationships:
                rels_per_identifier[rel.identifier][name].append(rel)

        valid_options = [
            [RelationshipDirection.BIDIR, RelationshipDirection.BIDIR],
            sorted([RelationshipDirection.INBOUND, RelationshipDirection.OUTBOUND]),
        ]

        for identifier, rels_per_kind in rels_per_identifier.items():
            # Per node kind, check if the directions are good
            for kind, rels in rels_per_kind.items():
                directions = sorted([rel.direction.value for rel in rels])
                if not (len(rels) == 1 or (len(rels) == 2 and directions == ["inbound", "outbound"])):
                    names_directions = [(rel.name, rel.direction.value) for rel in rels]
                    raise ValueError(
                        f"{kind}: Identifier of relationships must be unique for a given direction > {identifier!r} : {names_directions}"
                    ) from None

                # Continue if no other model is using this identifier
                if len(rels_per_kind) == 1:
                    continue

                # If this node has 2 relationships, BIDIRECTIONAL is not a valid option on the remote node
                if len(rels) == 2:
                    for rel in rels:
                        if (
                            rel.peer in list(rels_per_kind.keys())
                            and len(rels_per_kind[rel.peer]) == 1
                            and rels_per_kind[rel.peer][0].direction == RelationshipDirection.BIDIR
                        ):
                            raise ValueError(
                                f"{node.kind}: Incompatible direction detected on Reverse Relationship for {rel.name!r} ({identifier!r}) "
                                f" > {RelationshipDirection.BIDIR.value} "
                            ) from None

                elif (
                    len(rels) == 1
                    and rels[0].peer in list(rels_per_kind.keys())
                    and len(rels_per_kind[rels[0].peer]) == 1
                ):
                    peer_direction = rels_per_kind[rels[0].peer][0].direction
                    if sorted([peer_direction, rels[0].direction]) not in valid_options:
                        raise ValueError(
                            f"{node.kind}: Incompatible direction detected on Reverse Relationship for {rels[0].name!r} ({identifier!r})"
                            f" {rels[0].direction.value} <> {peer_direction.value}"
                        ) from None

    def validate_schema_path(
        self,
        node_schema: BaseNodeSchema,
        path: str,
        allowed_path_types: SchemaElementPathType,
        element_name: str | None = None,
    ) -> SchemaAttributePath:
        error_header = f"{node_schema.kind}"
        error_header += f".{element_name}" if element_name else ""

        try:
            schema_attribute_path = node_schema.parse_schema_path(path=path, schema=self)
        except AttributePathParsingError as exc:
            raise ValueError(f"{error_header}: {exc}") from exc

        if not (SchemaElementPathType.ATTR & allowed_path_types) and schema_attribute_path.is_type_attribute:
            raise ValueError(f"{error_header}: this property only supports relationships not attributes")

        if not (SchemaElementPathType.REL & allowed_path_types) and schema_attribute_path.is_type_relationship:
            raise ValueError(f"{error_header}: this property only supports attributes, not relationships")

        if not (SchemaElementPathType.ATTR_NO_PROP & allowed_path_types) and schema_attribute_path.is_type_attribute:
            required_properties = tuple(
                schema_attribute_path.attribute_schema.get_class().get_allowed_property_in_path()
            )
            if schema_attribute_path.attribute_property_name not in required_properties:
                raise ValueError(
                    f"{error_header}: invalid attribute, it must end with one of the following properties:"
                    f" {', '.join(required_properties)}. (`{path}`)"
                )

        if schema_attribute_path.is_type_relationship:
            if schema_attribute_path.relationship_schema.cardinality == RelationshipCardinality.ONE:
                if not SchemaElementPathType.REL_ONE & allowed_path_types:
                    raise ValueError(
                        f"{error_header}: cannot use {schema_attribute_path.relationship_schema.name} relationship,"
                        f" relationship must be of cardinality many. (`{path}`)"
                    )
                if (
                    not SchemaElementPathType.REL_ONE_OPTIONAL & allowed_path_types
                    and schema_attribute_path.relationship_schema.optional
                    and not (
                        schema_attribute_path.relationship_schema.name == "ip_namespace"
                        and isinstance(node_schema, NodeSchema)
                        and (node_schema.is_ip_address or node_schema.is_ip_prefix)
                    )
                ):
                    raise ValueError(
                        f"{error_header}: cannot use {schema_attribute_path.relationship_schema.name} relationship,"
                        f" relationship must be mandatory. (`{path}`)"
                    )

            if (
                schema_attribute_path.relationship_schema.cardinality == RelationshipCardinality.MANY
                and not SchemaElementPathType.REL_MANY & allowed_path_types
            ):
                raise ValueError(
                    f"{error_header}: cannot use {schema_attribute_path.relationship_schema.name} relationship,"
                    f" relationship must be of cardinality one (`{path}`)"
                )

            if schema_attribute_path.has_property and not SchemaElementPathType.REL_ATTR & allowed_path_types:
                raise ValueError(
                    f"{error_header}: cannot use attributes of related node, only the relationship. (`{path}`)"
                )
            if not schema_attribute_path.has_property and not SchemaElementPathType.RELS_NO_ATTR & allowed_path_types:
                raise ValueError(f"{error_header}: Must use attributes of related node. (`{path}`)")

        return schema_attribute_path

    def sync_uniqueness_constraints_and_unique_attributes(
        self, kinds: list[str] | None = None
    ) -> list[SchemaDerivation]:
        derivations: list[SchemaDerivation] = []
        target_names = kinds if kinds is not None else self.generic_names_without_templates + self.node_names
        for name in target_names:
            node_schema = self.get(name=name, duplicate=False)

            if not node_schema.unique_attributes and not node_schema.uniqueness_constraints:
                continue

            constraint_paths_by_unique_attr: dict[str, list[str]] = {}
            for constraint_paths in node_schema.uniqueness_constraints or []:
                if len(constraint_paths) > 1:
                    continue
                constraint_path = constraint_paths[0]
                try:
                    schema_attribute_path = node_schema.parse_schema_path(path=constraint_path, schema=self)
                except AttributePathParsingError as exc:
                    raise ValueError(
                        f"{node_schema.kind}: Requested unique constraint not found within node. (`{constraint_path}`)"
                    ) from exc

                if (
                    schema_attribute_path.is_type_attribute
                    and schema_attribute_path.attribute_property_name == "value"
                    and schema_attribute_path.attribute_schema
                ):
                    constraint_paths_by_unique_attr[schema_attribute_path.attribute_schema.name] = constraint_paths
            unique_attrs_in_constraints = set(constraint_paths_by_unique_attr)

            unique_attrs_in_attrs = {
                attr_schema.name for attr_schema in node_schema.unique_attributes if not attr_schema.inherited
            }
            attrs_to_make_unique = {
                attr_name
                for attr_name in unique_attrs_in_constraints - unique_attrs_in_attrs
                if not node_schema.get_attribute(name=attr_name).unique
            }
            attrs_to_add_to_constraints = unique_attrs_in_attrs - unique_attrs_in_constraints
            if not attrs_to_make_unique and not attrs_to_add_to_constraints:
                continue

            node_schema = self.get(name=name, duplicate=True)

            for attr_name in sorted(attrs_to_make_unique):
                attr_schema = node_schema.get_attribute(name=attr_name)
                derivations.append(
                    SchemaDerivation(
                        derived=attribute_unique_value(kind=name, attribute_name=attr_name),
                        sources=(
                            uniqueness_constraint_value(kind=name, paths=constraint_paths_by_unique_attr[attr_name]),
                        ),
                    )
                )
                attr_schema.unique = True

            if attrs_to_add_to_constraints:
                attr_names_by_added_path = {
                    f"{attr_name}__value": attr_name for attr_name in attrs_to_add_to_constraints
                }
                added_paths = sorted(attr_names_by_added_path)
                node_schema.uniqueness_constraints = (node_schema.uniqueness_constraints or []) + [
                    [path] for path in added_paths
                ]
                derivations.extend(
                    SchemaDerivation(
                        derived=uniqueness_constraint_value(kind=name, paths=[path]),
                        sources=(attribute_unique_value(kind=name, attribute_name=attr_names_by_added_path[path]),),
                    )
                    for path in added_paths
                )

            self.set(name=name, schema=node_schema)
        return derivations

    def validate_uniqueness_constraints(self) -> None:
        for name in self.all_names:
            node_schema = self.get(name=name, duplicate=False)

            if not node_schema.uniqueness_constraints:
                continue

            for constraint_paths in node_schema.uniqueness_constraints:
                for constraint_path in constraint_paths:
                    element_name = "uniqueness_constraints"
                    self.validate_schema_path(
                        node_schema=node_schema,
                        path=constraint_path,
                        allowed_path_types=SchemaElementPathType.ATTR_WITH_PROP
                        | SchemaElementPathType.REL_ONE_MANDATORY_NO_ATTR,
                        element_name=element_name,
                    )

    def validate_order_by(self) -> None:
        allowed_types = SchemaElementPathType.ATTR_WITH_PROP | SchemaElementPathType.REL_ONE_ATTR_WITH_PROP
        for name in self.all_names:
            node_schema = self.get(name=name, duplicate=False)

            if not node_schema.order_by:
                continue

            seen_targets: dict[tuple[str, ...], str] = {}
            for order_by_entry in node_schema.order_by:
                try:
                    parsed = parse_order_by_entry(entry=order_by_entry, node_schema=node_schema)
                except ValidationError as exc:
                    raise ValueError(f"{node_schema.kind}.order_by: {exc.message}") from exc

                if isinstance(parsed, (ParsedAttributeOrderBy, ParsedRelationshipAttributeOrderBy)):
                    self.validate_schema_path(
                        node_schema=node_schema,
                        path=strip_order_direction_suffix(order_by_entry),
                        allowed_path_types=allowed_types,
                        element_name="order_by",
                    )

                # ensure targets are not duplicated. ie. [name__value__asc, name__value__desc]
                if parsed.target_key in seen_targets:
                    previous = seen_targets[parsed.target_key]
                    target_label = ".".join(parsed.target_key[1:])
                    raise ValueError(
                        f"{node_schema.kind}.order_by: target {target_label!r} appears in order_by more than once "
                        f"(entries: {previous!r}, {parsed.raw!r}). Each target may appear at most once."
                    )
                seen_targets[parsed.target_key] = parsed.raw

    def validate_default_filters(self) -> None:
        for name in self.all_names:
            node_schema = self.get(name=name, duplicate=False)

            if not node_schema.default_filter:
                continue

            self.validate_schema_path(
                node_schema=node_schema,
                path=node_schema.default_filter,
                allowed_path_types=SchemaElementPathType.ATTR,
                element_name="default_filter",
            )

    def validate_default_values(self) -> None:
        for name in self.generic_names_without_templates + self.node_names:
            node_schema = self.get(name=name, duplicate=False)
            for node_attr in node_schema.local_attributes:
                if node_attr.default_value is None:
                    continue

                infrahub_attribute_type = ATTRIBUTE_TYPES[node_attr.kind].get_infrahub_class()
                try:
                    infrahub_attribute_type.validate_format(
                        value=node_attr.default_value, name=node_attr.name, schema=node_attr
                    )
                    infrahub_attribute_type.validate_content(
                        value=node_attr.default_value, name=node_attr.name, schema=node_attr
                    )
                except ValidationError as exc:
                    raise ValidationError(
                        f"{node_schema.namespace}{node_schema.name}: default value {exc.message}"
                    ) from exc

    def _is_attr_combination_unique(
        self, attrs_paths: list[str], uniqueness_constraints: list[list[str]] | None, unique_attribute_names: list[str]
    ) -> bool:
        """Return whether at least one combination of any length of `attrs_paths` is unique."""
        if unique_attribute_names:
            for attr_path in attrs_paths:
                for unique_attr_name in unique_attribute_names:
                    if attr_path.startswith(unique_attr_name):
                        return True

        if not uniqueness_constraints:
            return False

        unique_constraint_group_sets = [set(ucg) for ucg in uniqueness_constraints]
        for i in range(1, len(attrs_paths) + 1):
            for attr_combo in combinations(attrs_paths, i):
                if any(ucg == set(attr_combo) for ucg in unique_constraint_group_sets):
                    return True
        return False

    def validate_human_friendly_id(self) -> None:
        for name in self.generic_names_without_templates + self.node_names:
            node_schema = self.get(name=name, duplicate=False)

            if not node_schema.human_friendly_id:
                continue

            allowed_types = SchemaElementPathType.ATTR_WITH_PROP | SchemaElementPathType.REL_ONE_MANDATORY_ATTR

            # Mapping relationship identifiers -> list of attributes paths
            rel_schemas_to_paths: dict[str, tuple[MainSchemaTypes, list[str]]] = {}

            visited_paths: list[str] = []
            for hfid_path in node_schema.human_friendly_id:
                if config.SETTINGS.main.schema_strict_mode and hfid_path in visited_paths:
                    raise ValidationError(
                        f"HFID of {node_schema.kind} cannot use the same path more than once: {hfid_path}"
                    )

                visited_paths.append(hfid_path)
                schema_path = self.validate_schema_path(
                    node_schema=node_schema,
                    path=hfid_path,
                    allowed_path_types=allowed_types,
                    element_name="human_friendly_id",
                )

                if schema_path.is_type_relationship:
                    # Construct the name without relationship prefix to match with how it would be defined in peer schema uniqueness constraint
                    rel_identifier = schema_path.relationship_schema.identifier
                    if rel_identifier not in rel_schemas_to_paths:
                        rel_schemas_to_paths[rel_identifier] = (schema_path.related_schema, [])
                    rel_schemas_to_paths[rel_identifier][1].append(schema_path.attribute_path_as_str)

            if config.SETTINGS.main.schema_strict_mode:
                # For every relationship referred within hfid, check whether the combination of attributes is unique is the peer schema node
                for related_schema, attrs_paths in rel_schemas_to_paths.values():
                    if not self._is_attr_combination_unique(
                        attrs_paths=attrs_paths,
                        uniqueness_constraints=related_schema.uniqueness_constraints,
                        unique_attribute_names=[a.name for a in related_schema.unique_attributes],
                    ):
                        raise ValidationError(
                            f"HFID of {node_schema.kind} refers to peer {related_schema.kind}"
                            f" with a non-unique combination of attributes {attrs_paths}"
                        )

    def validate_required_relationships(self) -> None:
        reverse_dependency_map: dict[str, set[str]] = {}
        for name in self.node_names + self.generic_names_without_templates:
            node_schema = self.get(name=name, duplicate=False)
            for relationship_schema in node_schema.relationships:
                if relationship_schema.optional:
                    continue

                peer_kind = relationship_schema.peer
                if peer_kind in reverse_dependency_map.get(node_schema.kind, set()):
                    raise ValueError(
                        f"'{node_schema.kind}' and '{peer_kind}' cannot both have required relationships to one another."
                    )
                if peer_kind not in reverse_dependency_map:
                    reverse_dependency_map[peer_kind] = set()
                reverse_dependency_map[peer_kind].add(node_schema.kind)

    def validate_parent_component(self) -> None:
        # {parent_kind: {component_kind_1, component_kind_2, ...}}
        dependency_map: dict[str, set[str]] = defaultdict(set)
        for name in self.generic_names_without_templates + self.node_names:
            node_schema = self.get_node_or_generic_schema(name=name, duplicate=False)

            parent_relationships: list[RelationshipSchema] = []
            component_relationships: list[RelationshipSchema] = []
            for rel_schema in node_schema.relationships:
                if rel_schema.kind == RelationshipKind.PARENT and rel_schema.inherited is False:
                    parent_relationships.append(rel_schema)
                    dependency_map[rel_schema.peer].add(node_schema.kind)
                elif rel_schema.kind == RelationshipKind.COMPONENT:
                    component_relationships.append(rel_schema)
                    dependency_map[node_schema.kind].add(rel_schema.peer)

            if isinstance(node_schema, NodeSchema) and node_schema.inherit_from:
                for generic_schema_name in node_schema.inherit_from:
                    generic_schema = self.get_generic(name=generic_schema_name, duplicate=False)
                    generic_parent_relationships = generic_schema.get_relationships_of_kind(
                        relationship_kinds=[RelationshipKind.PARENT]
                    )
                    for gpr in generic_parent_relationships:
                        dependency_map[gpr.peer].add(node_schema.kind)
                    parent_relationships.extend(generic_parent_relationships)
                    generic_component_relationships = generic_schema.get_relationships_of_kind(
                        relationship_kinds=[RelationshipKind.COMPONENT]
                    )
                    for gcr in generic_component_relationships:
                        dependency_map[node_schema.kind].add(gcr.peer)

            if not parent_relationships and not component_relationships:
                continue

            self._validate_parents_one_schema(node_schema=node_schema, parent_relationships=parent_relationships)

        try:
            topological_sort(dependency_map)
        except DependencyCycleExistsError as exc:
            raise ValueError(f"Cycles exist among parents and components in schema: {exc.get_cycle_strings()}") from exc

    def _validate_parents_one_schema(
        self, node_schema: NodeSchema | GenericSchema, parent_relationships: list[RelationshipSchema]
    ) -> None:
        if not parent_relationships:
            return
        if len(parent_relationships) > 1:
            parent_names = [pr.name for pr in parent_relationships]
            raise ValueError(
                f"{node_schema.kind}: Only one relationship of type parent is allowed, but all the following are of type parent: {parent_names}"
            )

        parent_relationship = parent_relationships[0]
        if parent_relationship.cardinality != RelationshipCardinality.ONE:
            raise ValueError(
                f"{node_schema.kind}.{parent_relationship.name}: Relationship of type parent must be cardinality=one"
            )
        if parent_relationship.optional is True:
            raise ValueError(
                f"{node_schema.kind}.{parent_relationship.name}: Relationship of type parent must not be optional"
            )

    def validate_names(self) -> None:
        for name in self.all_names:
            node = self.get(name=name, duplicate=False)

            if names_dup := duplicates(node.attribute_names + node.relationship_names):
                raise ValueError(
                    f"{node.kind}: Names of attributes and relationships must be unique : {names_dup}"
                ) from None

            if node.kind in INTERNAL_SCHEMA_NODE_KINDS:
                continue

            for attr in node.attributes:
                if attr.name in RESERVED_ATTR_REL_NAMES or (
                    isinstance(node, GenericSchema) and attr.name in RESERVED_ATTR_GEN_NAMES
                ):
                    raise ValueError(
                        f"{node.kind}: {attr.name!r} is a reserved name (attribute: {attr.name!r}). "
                        "Rename this attribute or relationship."
                    )
                if "__" in attr.name:
                    raise ValueError(
                        f"{node.kind}: '{attr.name}' cannot be used as an attribute name because"
                        " it contains '__', which is reserved as the schema path separator."
                    )
            for rel in node.relationships:
                if rel.name in RESERVED_ATTR_REL_NAMES or (
                    isinstance(node, GenericSchema) and rel.name in RESERVED_ATTR_GEN_NAMES
                ):
                    raise ValueError(
                        f"{node.kind}: {rel.name!r} is a reserved name (relationship: {rel.name!r}). "
                        "Rename this attribute or relationship."
                    )
                if "__" in rel.name:
                    raise ValueError(
                        f"{node.kind}: '{rel.name}' cannot be used as a relationship name"
                        " because it contains '__', which is reserved as the schema path separator."
                    )

    def validate_restricted_namespaces_from_generic(self) -> None:
        """Ensure that every node which inherit from a generic node containing restricted namespaces are following on.

        the rules.

        Raises:
            ValueError: When a node's namespace is not allowed by the restricted_namespaces of an inherited generic.

        """
        for name in self.nodes:
            node = self.get_node(name=name, duplicate=False)

            for generic_name in node.inherit_from:
                generic_name_node = self.get_generic(name=generic_name, duplicate=False)
                if (
                    generic_name_node.restricted_namespaces is not None
                    and node.namespace not in generic_name_node.restricted_namespaces
                ):
                    raise ValueError(
                        f"Generic node '{generic_name}' has restricted namespaces: "
                        f"{generic_name_node.restricted_namespaces}. The node '{name}' does not comply "
                        f"with this restriction as its namespace is '{node.namespace}'."
                    )

    def validate_python_keywords(self) -> None:
        """Validate that attribute and relationship names don't use Python keywords.

        Raises:
            ValueError: When an attribute name is a Python keyword, or when a relationship name is a Python keyword in strict mode.

        """
        for name in self.all_names:
            node = self.get(name=name, duplicate=False)

            # Check for Python keywords in attribute names
            for attribute in node.attributes:
                if keyword.iskeyword(attribute.name):
                    raise ValueError(
                        f"Python keyword '{attribute.name}' cannot be used as an attribute name on '{node.kind}'"
                    )

            # Check for Python keywords in relationship names
            if config.SETTINGS.main.schema_strict_mode:
                for relationship in node.relationships:
                    if keyword.iskeyword(relationship.name):
                        raise ValueError(
                            f"Python keyword '{relationship.name}' cannot be used as a relationship name on '{node.kind}' when using strict mode"
                        )

    def _validate_common_parent(self, node: NodeSchema, rel: RelationshipSchema) -> None:
        if not rel.common_parent:
            return

        peer_schema = self.get(name=rel.peer, duplicate=False)
        if not node.has_parent_relationship:
            raise ValueError(
                f"{node.kind}: Relationship {rel.name!r} defines 'common_parent' but node does not have a parent relationship"
            )

        try:
            parent_rel = peer_schema.get_relationship(name=rel.common_parent)
        except ValueError as exc:
            raise ValueError(
                f"{node.kind}: Relationship {rel.name!r} defines 'common_parent' but '{rel.peer}.{rel.common_parent}' does not exist"
            ) from exc

        if parent_rel.kind != RelationshipKind.PARENT:
            raise ValueError(
                f"{node.kind}: Relationship {rel.name!r} defines 'common_parent' but '{rel.peer}.{rel.common_parent} is not of kind 'parent'"
            )

    def validate_kinds(self) -> None:
        for name in list(self.nodes.keys()):
            node = self.get_node(name=name, duplicate=False)

            for generic_kind in node.inherit_from:
                if self.has(name=generic_kind):
                    generic = self.get(name=generic_kind, duplicate=False)
                    if not isinstance(generic, GenericSchema):
                        raise ValueError(
                            f"{node.kind}: Only generic model can be used as part of inherit_from, {generic_kind!r} is not a valid entry."
                        ) from None
                    if generic.state == HashableModelState.ABSENT and node.state != HashableModelState.ABSENT:
                        raise ValueError(
                            _removed_generic_still_inherited_error(generic_kind=generic_kind, kind=node.kind)
                        )
                else:
                    raise ValueError(
                        f"{node.kind}: {generic_kind!r} is not a invalid Generic to inherit from"
                    ) from None

            for rel in node.relationships:
                if rel.peer == InfrahubKind.GENERICGROUP:
                    continue
                if not self.has(rel.peer) or self.get(rel.peer, duplicate=False).state == HashableModelState.ABSENT:
                    raise ValueError(
                        f"{node.kind}: Relationship {rel.name!r} is referring an invalid peer {rel.peer!r}"
                    ) from None

                self._validate_common_parent(node=node, rel=rel)

                if rel.common_relatives:
                    peer_schema = self.get(name=rel.peer, duplicate=False)
                    for common_relatives_rel_name in rel.common_relatives:
                        if common_relatives_rel_name not in peer_schema.relationship_names:
                            raise ValueError(
                                f"{node.kind}: Relationship {rel.name!r} set 'common_relatives' with invalid relationship from '{rel.peer}'"
                            ) from None

    def validate_attribute_parameters(self, default_branch_schema: SchemaBranch | None = None) -> None:
        for name in self.generics:
            generic_schema = self.get_generic(name=name, duplicate=False)
            for attribute in generic_schema.attributes:
                if attribute.kind == "NumberPool":
                    self._validate_number_pool_scope(
                        kind_schema=generic_schema,
                        attribute=attribute,
                        default_branch_schema=default_branch_schema,
                    )

        for name in self.nodes:
            node_schema = self.get_node(name=name, duplicate=False)
            for attribute in node_schema.attributes:
                if attribute.kind == "NumberPool":
                    self._validate_number_pool_parameters(node_schema=node_schema, attribute=attribute)
                    # The generic's declaration resolves once on the generic, while each implementing node can still
                    # make an element optional or the tracked attribute unique on its own.
                    self._validate_number_pool_scope(
                        kind_schema=node_schema,
                        attribute=attribute,
                        default_branch_schema=default_branch_schema,
                        on_implementing_node=attribute.inherited,
                    )

    def _validate_number_pool_scope(
        self,
        kind_schema: NodeSchema | GenericSchema,
        attribute: AttributeSchema,
        default_branch_schema: SchemaBranch | None,
        on_implementing_node: bool = False,
    ) -> None:
        """Refuse a NumberPool declaration whose allocation scope cannot divide its pool on this schema.

        An attribute not attached to a pool yet must also fit the scoped pool the default branch holds for the same
        kind and attribute. A declared scope then resolves against the default branch for a new declaration, and on
        this schema once the pool exists.

        Args:
            kind_schema: The kind that declares the attribute.
            attribute: The NumberPool attribute to check; an attribute of another kind is ignored.
            default_branch_schema: The schema of the default branch, or None when it is not known.
            on_implementing_node: Whether the attribute is the copy a node inherits from a generic, whose pool belongs
                to the generic.

        Raises:
            ValidationError: When the kind cannot use the scoped pool of the default branch, or when a scope element
                cannot divide the pool; the message names the kind and the attribute.

        """
        if not isinstance(attribute.parameters, NumberPoolParameters):
            return
        if not on_implementing_node and attribute.parameters.number_pool_id is None:
            self._validate_default_branch_pool(
                kind_schema=kind_schema, attribute=attribute, default_branch_schema=default_branch_schema
            )
        if not attribute.parameters.allocation_scope:
            return
        pool_exists = on_implementing_node or attribute.parameters.number_pool_id is not None
        # Only a new declaration resolves against the default branch.
        # The candidate is the default branch's schema when the change is made on the default branch itself.
        resolving_schema = (
            self
            if pool_exists or default_branch_schema is None or default_branch_schema.name == self.name
            else default_branch_schema
        )
        try:
            DeclaredScopeValidator().validate(
                candidate=self,
                default_branch_schema=resolving_schema,
                kind=kind_schema.kind,
                tracked_attribute=attribute.name,
                entries=attribute.parameters.allocation_scope,
                pool_exists=pool_exists,
            )
        except ValidationError as exc:
            raise ValidationError(
                f"{kind_schema.kind}.{attribute.name}: allocation_scope: {scope_refusal_reason(error=exc)}"
            ) from exc

    def _validate_default_branch_pool(
        self,
        kind_schema: NodeSchema | GenericSchema,
        attribute: AttributeSchema,
        default_branch_schema: SchemaBranch | None,
    ) -> None:
        """Refuse a NumberPool attribute whose kind cannot use the scoped pool the default branch holds for it.

        Nothing is checked on the default branch itself, or when the default branch does not define the kind or the
        attribute, or holds no scoped pool for them.

        Args:
            kind_schema: The kind that declares the attribute on this branch.
            attribute: The NumberPool attribute, not attached to a pool on this branch yet.
            default_branch_schema: The schema of the default branch, or None when it is not known.

        Raises:
            ValidationError: When the kind on this branch lacks a field the pool of the default branch is scoped by,
                or holds it with another id; the message names the kind and the attribute.

        """
        if default_branch_schema is None or default_branch_schema.name == self.name:
            return
        if not default_branch_schema.has(name=kind_schema.kind):
            return
        default_attribute = default_branch_schema.get(name=kind_schema.kind, duplicate=False).get_attribute_or_none(
            name=attribute.name
        )
        if (
            default_attribute is None
            or not isinstance(default_attribute.parameters, NumberPoolParameters)
            or default_attribute.parameters.number_pool_id is None
            or not default_attribute.parameters.allocation_scope
        ):
            return
        try:
            DeclaredScopeValidator().validate_default_branch_pool(
                candidate=self,
                default_branch_schema=default_branch_schema,
                kind=kind_schema.kind,
                default_entries=default_attribute.parameters.allocation_scope,
            )
        except ValidationError as exc:
            raise ValidationError(
                f"{kind_schema.kind}.{attribute.name}: allocation_scope: {scope_refusal_reason(error=exc)}"
            ) from exc

    def _validate_number_pool_parameters(self, node_schema: NodeSchema, attribute: AttributeSchema) -> None:
        if attribute.optional:
            raise ValidationError(f"{node_schema.kind}.{attribute.name} is a NumberPool it can't be optional")

        if not attribute.read_only:
            raise ValidationError(
                f"{node_schema.kind}.{attribute.name} is a NumberPool it has to be a read_only attribute"
            )

        if attribute.inherited:
            # Validate that the attribute isn't inherited from multiple generics
            generics_with_attribute = []
            for generic_name in node_schema.inherit_from:
                generic_schema = self.get_generic(name=generic_name, duplicate=False)
                if attribute.name in generic_schema.attribute_names:
                    generics_with_attribute.append(generic_schema)

            if len(generics_with_attribute) > 1:
                generic_kinds = [g.kind for g in generics_with_attribute]
                raise ValidationError(
                    f"{node_schema.kind}.{attribute.name} is a NumberPool inherited from more than one generic: {generic_kinds}"
                )
        else:
            for generic_name in node_schema.inherit_from:
                generic_schema = self.get_generic(name=generic_name, duplicate=False)
                if attribute.name in generic_schema.attribute_names:
                    raise ValidationError(
                        f"Overriding '{node_schema.kind}.{attribute.name}' NumberPool attribute from generic '{generic_name}' is not supported"
                    )

    def validate_computed_attributes(self) -> None:
        self.computed_attributes = ComputedAttributes()
        self._validate_node_computed_attributes()
        self._validate_generic_computed_attributes()

    def _validate_node_computed_attributes(self) -> None:
        """Validate and register computed attributes defined directly on nodes."""
        for name in self.nodes:
            node_schema = self.get_node(name=name, duplicate=False)
            for attribute in node_schema.attributes:
                self._validate_computed_attribute(node=node_schema, attribute=attribute)

    def _validate_generic_computed_attributes(self) -> None:
        """Ensure no node inherits the same computed attribute from multiple generics.

        Raises:
            ValueError: When a node inherits a computed attribute with the same name from more than one generic.

        """
        defined_from_generic: dict[str, str] = {}
        for name in self.generics:
            generic_schema = self.get_generic(name=name, duplicate=False)
            for attribute in generic_schema.attributes:
                if attribute.computed_attribute and attribute.computed_attribute.kind != ComputedAttributeKind.USER:
                    for inheriting_node in generic_schema.used_by:
                        node_schema = self.get_node(name=inheriting_node, duplicate=False)
                        attribute_key = f"{node_schema.kind}__{attribute.name}"
                        if duplicate := defined_from_generic.get(attribute_key):
                            raise ValueError(
                                f"{node_schema.kind}: {attribute.name!r} is declared as a computed attribute"
                                f" from multiple generics {sorted([duplicate, generic_schema.kind])}"
                            )
                        defined_from_generic[attribute_key] = generic_schema.kind

    def _validate_computed_attribute(self, node: NodeSchema, attribute: AttributeSchema) -> None:
        if not attribute.computed_attribute or attribute.computed_attribute.kind == ComputedAttributeKind.USER:
            return

        if not attribute.read_only:
            raise ValueError(
                f"{node.kind}: Attribute {attribute.name!r} is a computed attribute but not marked as read_only"
            )
        if attribute.kind not in VALID_COMPUTED_ATTRIBUTE_KINDS:
            raise ValueError(
                f"{node.kind}: Attribute {attribute.name!r} is a computed attribute only {VALID_COMPUTED_ATTRIBUTE_KINDS} kinds are supported."
            )

        if (
            attribute.computed_attribute.kind == ComputedAttributeKind.JINJA2
            and not attribute.computed_attribute.jinja2_template
        ):
            raise ValueError(
                f"{node.kind}: Attribute {attribute.name!r} is a computed jinja2 attribute but no logic is defined"
            )
        if (
            attribute.computed_attribute.kind == ComputedAttributeKind.JINJA2
            and attribute.computed_attribute.jinja2_template
        ):
            allowed_path_types = (
                SchemaElementPathType.ATTR_WITH_PROP
                | SchemaElementPathType.REL_ONE_MANDATORY_ATTR_WITH_PROP
                | SchemaElementPathType.REL_ONE_ATTR_WITH_PROP
            )

            jinja_template = InfrahubJinja2Template(template=attribute.computed_attribute.jinja2_template)
            context = ExecutionContext.CORE
            if not config.SETTINGS.security.restrict_untrusted_jinja2_filters:
                context |= ExecutionContext.LOCAL
            try:
                variables = jinja_template.get_variables()
                jinja_template.validate(context=context)
            except JinjaTemplateOperationViolationError as exc:
                raise ValueError(
                    f"{node.kind}: Attribute {attribute.name!r} is assigned by a jinja2 template, but has an invalid template: {exc.message}"
                ) from exc

            except JinjaTemplateError as exc:
                raise ValueError(
                    f"{node.kind}: Attribute {attribute.name!r} is assigned by a jinja2 template, but has an invalid template: : {exc.message}"
                ) from exc

            for variable in variables:
                try:
                    schema_path = self.validate_schema_path(
                        node_schema=node, path=variable, allowed_path_types=allowed_path_types
                    )
                except ValueError as exc:
                    raise ValueError(
                        f"{node.kind}: Attribute {attribute.name!r} the '{variable}' variable is not found within the schema path"
                    ) from exc

                if schema_path.is_type_attribute and schema_path.active_attribute_schema.name == attribute.name:
                    raise ValueError(
                        f"{node.kind}: Attribute {attribute.name!r} the '{variable}' variable is a reference to itself"
                    )

                self.computed_attributes.register_computed_jinja2(
                    node=node, attribute=attribute, schema_path=schema_path
                )

        elif attribute.computed_attribute.kind == ComputedAttributeKind.TRANSFORM_PYTHON and not attribute.optional:
            raise ValueError(
                f"{node.kind}: Attribute {attribute.name!r} is a computed transform, it can't be mandatory"
            )

        elif attribute.computed_attribute.kind == ComputedAttributeKind.TRANSFORM_PYTHON:
            self.computed_attributes.add_python_attribute(node=node, attribute=attribute)

    def validate_count_against_cardinality(self) -> None:
        """Validate every RelationshipSchema cardinality against the min_count and max_count.

        Raises:
            ValueError: When a relationship's min_count or max_count is inconsistent with its declared cardinality.

        """
        for name in self.all_names:
            node = self.get(name=name, duplicate=False)

            for rel in node.relationships:
                if rel.cardinality == RelationshipCardinality.ONE:
                    if not rel.optional and (rel.min_count != 1 or rel.max_count != 1):
                        raise ValueError(
                            f"{node.kind}: Relationship {rel.name!r} is defined as cardinality.ONE but min_count or max_count are not 1"
                        ) from None
                elif rel.cardinality == RelationshipCardinality.MANY:
                    if rel.max_count and rel.min_count > rel.max_count:
                        raise ValueError(
                            f"{node.kind}: Relationship {rel.name!r} min_count must be lower than max_count"
                        )
                    if rel.max_count == 1:
                        raise ValueError(
                            f"{node.kind}: Relationship {rel.name!r} max_count must be 0 or greater than 1 when cardinality is MANY"
                        )

    def validate_inherited_relationships_fields(self) -> None:
        for name in self.node_names:
            node_schema = self.get_node(name=name, duplicate=False)
            if not node_schema.inherit_from:
                continue

            self.validate_node_inherited_relationship_fields(node_schema)

    def validate_node_inherited_relationship_fields(self, node_schema: NodeSchema) -> None:
        generics = [self.get(name=node_name, duplicate=False) for node_name in node_schema.inherit_from]
        relationship_names = [node.relationship_names for node in generics]
        related_relationship_names = set().union(
            *[
                set(relationship_name_a) & set(relationship_name_b)
                for index, relationship_name_a in enumerate(relationship_names)
                for relationship_name_b in relationship_names[index + 1 :]
            ]
        )
        # Check that the relationship properties match
        # for every generic node in generics list having related relationship names
        for index, generic_a in enumerate(generics):
            for generic_b in generics[index + 1 :]:
                for relationship_name in related_relationship_names:
                    try:
                        relationship_a = generic_a.get_relationship(name=relationship_name)
                        relationship_b = generic_b.get_relationship(name=relationship_name)
                    except ValueError:
                        continue

                    matched, _property = self._check_relationship_properties_match(
                        relationship_a=relationship_a, relationship_b=relationship_b
                    )
                    if not matched:
                        raise ValueError(
                            f"{node_schema.kind} inherits from '{generic_a.kind}' & '{generic_b.kind}'"
                            f" with different '{_property}' on the '{relationship_name}' relationship"
                        )

    def _check_relationship_properties_match(
        self, relationship_a: RelationshipSchema, relationship_b: RelationshipSchema
    ) -> tuple[bool, str | None]:
        compulsorily_matching_properties = (
            "name",
            "peer",
            "kind",
            "identifier",
            "cardinality",
            "min_count",
            "max_count",
            "common_parent",
            "common_relatives",
            "optional",
            "branch",
            "direction",
            "on_delete",
            "read_only",
            "hierarchical",
            "allow_override",
        )
        for _property in compulsorily_matching_properties:
            if not hasattr(relationship_a, _property) or not hasattr(relationship_b, _property):
                continue

            equal_delete_actions = (None, RelationshipDeleteBehavior.NO_ACTION)
            if (
                _property == "on_delete"
                and getattr(relationship_a, _property) in equal_delete_actions
                and getattr(relationship_b, _property) in equal_delete_actions
            ):
                continue

            if getattr(relationship_a, _property) != getattr(relationship_b, _property):
                return False, _property
        return True, None

    def process_dropdowns(self) -> list[SchemaDerivation]:
        """Sort the choices of each dropdown attribute and complete their colors, labels and descriptions.

        Returns one record for each attribute whose choices it changed, with the choices as given as its source.
        """
        derivations: list[SchemaDerivation] = []
        for name in self.all_names:
            stored_node = self.get(name=name, duplicate=False)

            if not any(attr.kind == "Dropdown" and attr.choices for attr in stored_node.attributes):
                continue

            node = stored_node.duplicate()
            changed = False

            for attr in node.attributes:
                if attr.kind != "Dropdown" or not attr.choices:
                    continue

                previous_choices = [choice.duplicate() for choice in attr.choices]
                sorted_choices = sorted(attr.choices, key=lambda x: x.name, reverse=True)
                defined_colors = [choice.color for choice in sorted_choices if choice.color]
                for choice in sorted_choices:
                    if not choice.color:
                        choice.color = select_color(defined_colors)
                    if not choice.label:
                        choice.label = format_label(choice.name)
                    if not choice.description:
                        choice.description = ""

                if previous_choices != sorted_choices:
                    attr.choices = sorted_choices
                    changed = True
                    derivations.append(
                        element_property_derivation(
                            kind=name,
                            path_type=SchemaPathType.ATTRIBUTE,
                            element_name=attr.name,
                            derived_property=CHOICES_PROPERTY,
                            source_properties=(CHOICES_PROPERTY,),
                        )
                    )

            if changed:
                schema_hash = self.set(name=name, schema=node)
                # The hash leaves out the order of the choices, so the sorted copy replaces a cached node that differs only in that order.
                if self._differs_only_in_choice_order(cached_node=self._cache[schema_hash], node=node):
                    self._cache[schema_hash] = node
        return derivations

    @staticmethod
    def _differs_only_in_choice_order(cached_node: MainSchemaTypes, node: MainSchemaTypes) -> bool:
        if cached_node is node:
            return False
        without_choices: dict[str, Any] = {"attributes": {"__all__": {"choices"}}}
        if cached_node.model_dump(exclude=without_choices) != node.model_dump(exclude=without_choices):
            return False
        return all(
            sorted(cached_attr.choices or [], key=lambda choice: choice.name)
            == sorted(node_attr.choices or [], key=lambda choice: choice.name)
            for cached_attr, node_attr in zip(cached_node.attributes, node.attributes, strict=True)
        )

    def process_labels(self) -> None:
        def check_if_need_to_update_label(node: MainSchemaTypes) -> bool:
            if not node.label:
                return True
            return any(not item.label for item in node.relationships + node.attributes)

        for name in self.all_names:
            node = self.get(name=name, duplicate=False)

            if not check_if_need_to_update_label(node):
                continue

            node = node.duplicate()
            if not node.label:
                node.label = format_label(node.name)

            for attr in node.attributes:
                if not attr.label:
                    attr.label = format_label(attr.name)

            for rel in node.relationships:
                if not rel.label:
                    rel.label = format_label(rel.name)

            self.set(name=name, schema=node)

    def process_relationships(self) -> None:
        for name in self.all_names:
            node = self.get(name=name, duplicate=False)

            schema_to_update: NodeSchema | GenericSchema | None = None
            for relationship in node.relationships:
                if relationship.on_delete is not None:
                    continue
                if not schema_to_update:
                    schema_to_update = node.duplicate()

                relationship_to_update = schema_to_update.get_relationship(name=relationship.name)
                if relationship.kind == RelationshipKind.COMPONENT:
                    relationship_to_update.on_delete = RelationshipDeleteBehavior.CASCADE
                else:
                    relationship_to_update.on_delete = RelationshipDeleteBehavior.NO_ACTION

            if schema_to_update:
                self.set(name=schema_to_update.kind, schema=schema_to_update)

    def process_human_friendly_id(
        self, kinds: list[str] | None = None, raise_parsing_errors: bool = True
    ) -> list[SchemaDerivation]:
        """For each schema node, if there is no HFID defined, set it with:

        - The first unique attribute if existing
        - Otherwise the first uniqueness constraint with a single attribute.

        Also, HFID is added to the uniqueness constraints.
        """
        derivations: list[SchemaDerivation] = []
        target_names = kinds if kinds is not None else self.generic_names_without_templates + self.node_names
        for name in target_names:
            derivations.extend(self._derive_human_friendly_id(name=name, raise_parsing_errors=raise_parsing_errors))
            derivations.extend(
                self._propagate_human_friendly_id_to_constraints(name=name, raise_parsing_errors=raise_parsing_errors)
            )
        return derivations

    def _derive_human_friendly_id(self, name: str, raise_parsing_errors: bool) -> list[SchemaDerivation]:
        """Set node.human_friendly_id from unique attributes or single-attribute constraints.

        No-op if the node already has an HFID. Tries `unique_attributes` first, then
        falls back to the first single-attribute entry in `uniqueness_constraints`.
        Path-parsing failures during the constraint path resolution are re-raised
        when `raise_parsing_errors=True` and silently skipped otherwise (the error
        will surface later in process_validate as a structured ValueError).

        Raises:
            AttributePathParsingError: When a uniqueness constraint path cannot be parsed and `raise_parsing_errors` is True.

        """
        node = self.get(name=name, duplicate=False)
        if node.human_friendly_id:
            return []

        if node.unique_attributes:
            node = self.get(name=name, duplicate=True)
            first_unique_attribute_name = node.unique_attributes[0].name
            node.human_friendly_id = [f"{first_unique_attribute_name}__value"]
            self.set(name=node.kind, schema=node)
            return [
                SchemaDerivation(
                    derived=human_friendly_id_value(kind=name),
                    sources=(attribute_unique_value(kind=name, attribute_name=first_unique_attribute_name),),
                )
            ]

        # if no human_friendly_id and a uniqueness_constraint with a single attribute exists
        # then use that attribute as the human_friendly_id
        if not node.uniqueness_constraints:
            return []

        for constraint_paths in node.uniqueness_constraints:
            if len(constraint_paths) > 1:
                continue
            constraint_path = constraint_paths[0]
            try:
                schema_path = node.parse_schema_path(path=constraint_path, schema=self)
            except AttributePathParsingError:
                if raise_parsing_errors:
                    raise
                continue
            if (
                schema_path.is_type_attribute
                and schema_path.attribute_property_name == "value"
                and schema_path.attribute_schema
            ):
                node = self.get(name=name, duplicate=True)
                node.human_friendly_id = [f"{schema_path.attribute_schema.name}__value"]
                self.set(name=node.kind, schema=node)
                return [
                    SchemaDerivation(
                        derived=human_friendly_id_value(kind=name),
                        sources=(uniqueness_constraint_value(kind=name, paths=constraint_paths),),
                    )
                ]
        return []

    def _propagate_human_friendly_id_to_constraints(
        self, name: str, raise_parsing_errors: bool
    ) -> list[SchemaDerivation]:
        """Append the HFID-derived constraint to node.uniqueness_constraints if not already present.

        Presence is the set of fields, so an existing constraint with the same fields in a
        different order is kept as-is. A subset or superset does not count as the same constraint.
        No-op if the node has no HFID or the conversion produces an empty constraint.
        Path-parsing failures from `convert_hfid_to_uniqueness_constraint` are re-raised
        when `raise_parsing_errors=True` and silently skipped otherwise.

        Raises:
            AttributePathParsingError: When the HFID conversion fails to parse a path and `raise_parsing_errors` is True.

        """
        node = self.get(name=name, duplicate=False)
        try:
            hfid_uniqueness_constraint = node.convert_hfid_to_uniqueness_constraint(schema_branch=self)
        except AttributePathParsingError:
            if raise_parsing_errors:
                raise
            return []
        if not hfid_uniqueness_constraint:
            return []

        # Make sure there is no duplicate regarding generics values.
        hfid_fields = set(hfid_uniqueness_constraint)
        if any(set(constraint) == hfid_fields for constraint in node.uniqueness_constraints or []):
            return []
        node = self.get(name=name, duplicate=True)
        node.uniqueness_constraints = [*(node.uniqueness_constraints or []), hfid_uniqueness_constraint]
        self.set(name=node.kind, schema=node)
        return [
            SchemaDerivation(
                derived=uniqueness_constraint_value(kind=name, paths=hfid_uniqueness_constraint),
                sources=(human_friendly_id_value(kind=name),),
            )
        ]

    def register_human_friendly_id(self) -> None:
        """Register HFID automations.

        Register the HFIDs after all processing and validation has been done.
        """
        self.hfids = HFIDs()
        for name in self.generic_names_without_templates + self.node_names:
            node_schema = self.get(name=name, duplicate=False)

            if not node_schema.human_friendly_id:
                continue

            allowed_types = SchemaElementPathType.ATTR_WITH_PROP | SchemaElementPathType.REL_ONE_MANDATORY_ATTR

            for hfid_path in node_schema.human_friendly_id:
                schema_path = self.validate_schema_path(
                    node_schema=node_schema,
                    path=hfid_path,
                    allowed_path_types=allowed_types,
                    element_name="human_friendly_id",
                )

                if node_schema.is_node_schema and node_schema.namespace not in {"Schema", "Internal"}:
                    self.hfids.register_hfid_schema_path(
                        kind=node_schema.kind, schema_path=schema_path, hfid=node_schema.human_friendly_id
                    )

    def process_hierarchy(self) -> list[SchemaDerivation]:
        """Set the generic of the hierarchy of each node in its `inherit_from` and as its default parent and children.

        Raises:
            ValueError: When a node states a parent or children without a hierarchy, or names a kind that does not exist.

        """
        derivations: list[SchemaDerivation] = []
        for name in self.nodes:
            node = self.get_node(name=name, duplicate=False)

            if not node.hierarchy and not node.parent and not node.children:
                continue

            if not node.hierarchy and (node.parent is not None or node.children is not None):
                raise ValueError(f"{node.kind} Hierarchy must be provided if either parent or children is defined.")

            if node.hierarchy not in self.generics:
                # TODO add a proper exception for all schema related issue
                raise ValueError(f"{node.kind} Unable to find the generic {node.hierarchy!r} provided in 'hierarchy'.")

            node = node.duplicate()
            hierarchy_value = node_property_value(kind=node.kind, property_name=HIERARCHY_PROPERTY)
            changed = False

            if node.hierarchy and node.hierarchy not in node.inherit_from:
                node.inherit_from.append(node.hierarchy)
                changed = True
                derivations.append(
                    SchemaDerivation(
                        derived=inherit_from_value(kind=node.kind, generic_kind=node.hierarchy),
                        sources=(hierarchy_value,),
                    )
                )

            if node.parent is None:
                node.parent = node.hierarchy
                changed = True
                derivations.append(
                    SchemaDerivation(
                        derived=node_property_value(kind=node.kind, property_name=PARENT_PROPERTY),
                        sources=(hierarchy_value,),
                    )
                )
            elif node.parent and node.parent not in list(self.nodes.keys()) + list(self.generics.keys()):
                raise ValueError(f"{node.kind} Unable to find the node {node.parent!r} provided in 'parent'.")

            if node.children is None:
                node.children = node.hierarchy
                changed = True
                derivations.append(
                    SchemaDerivation(
                        derived=node_property_value(kind=node.kind, property_name=CHILDREN_PROPERTY),
                        sources=(hierarchy_value,),
                    )
                )
            elif node.children and node.children not in list(self.nodes.keys()) + list(self.generics.keys()):
                raise ValueError(f"{node.kind} Unable to find the node {node.children!r} provided in 'children'.")

            if changed:
                self.set(name=name, schema=node)
        return derivations

    def _get_generic_fields_map(
        self, node_schema: MainSchemaTypes
    ) -> dict[str, tuple[GenericSchema, AttributeSchema | RelationshipSchema]]:
        generic_fields_map: dict[str, tuple[GenericSchema, AttributeSchema | RelationshipSchema]] = {}
        if isinstance(node_schema, NodeSchema) and node_schema.inherit_from:
            for generic_kind in node_schema.inherit_from:
                generic_schema = self.get_generic(name=generic_kind, duplicate=False)
                for generic_attr in generic_schema.attributes:
                    if generic_attr.name in node_schema.attribute_names:
                        generic_fields_map[generic_attr.name] = (generic_schema, generic_attr)
                        continue
                for generic_rel in generic_schema.relationships:
                    if generic_rel.name in node_schema.relationship_names:
                        generic_fields_map[generic_rel.name] = (generic_schema, generic_rel)
                        continue
        return generic_fields_map

    def _rebuild_sections_without_generics(
        self, node: NodeSchema, node_inheritance_handler: NodeInheritanceHandler
    ) -> None:
        if not any(section.inherited for section in node.sections):
            return
        rebuilt = node.model_copy()
        node_inheritance_handler.inherit_sections(node=rebuilt, interfaces=[])
        if rebuilt.sections != node.sections:
            self.set(name=node.kind, schema=rebuilt)

    def process_inheritance(self) -> list[SchemaDerivation]:
        """Extend each node with what it inherits from its generics, and return the records of the values it changed.

        Raises:
            ValueError: When a node inherits from incompatible generics or references a generic that does not exist.

        """
        derivations: list[SchemaDerivation] = []
        generics_used_by = defaultdict(list)
        node_inheritance_handler = NodeInheritanceHandler()
        inheriting_nodes: dict[str, list[str]] = {}

        # For all node_schema, add the attributes & relationships from the generic / interface
        for name in self.nodes:
            node = self.get_node(name=name, duplicate=False)

            if node.inherit_from or node.namespace == "Builtin" or node.namespace not in RESTRICTED_NAMESPACES:
                generics_used_by[InfrahubKind.NODE].append(node.kind)

            if not node.inherit_from:
                self._rebuild_sections_without_generics(node=node, node_inheritance_handler=node_inheritance_handler)
                continue

            up_to_date = self._up_to_date_inheritance.get(name) == (
                self.nodes[name],
                tuple(self.generics.get(generic_kind) for generic_kind in node.inherit_from),
            )
            if not up_to_date:
                node = node.duplicate()

            if InfrahubKind.IPPREFIX in node.inherit_from and InfrahubKind.IPADDRESS in node.inherit_from:
                raise ValueError(
                    f"{node.kind} cannot inherit from both {InfrahubKind.IPPREFIX} and {InfrahubKind.IPADDRESS}"
                )

            generic_with_hierarchical_support = []
            generics: list[GenericSchema] = []
            for generic_kind in node.inherit_from:
                if generic_kind not in self.generics:
                    # TODO add a proper exception for all schema related issue
                    raise ValueError(f"{node.kind} Unable to find the generic {generic_kind}")

                generic_kind_schema = self.get_generic(generic_kind, duplicate=False)
                generics.append(generic_kind_schema)
                if generic_kind_schema.hierarchical:
                    generic_with_hierarchical_support.append(generic_kind)

                # Perform checks to validate that the node is not breaking inheritance rules
                node.validate_inheritance(interface=generic_kind_schema)

                # Store the list of node referencing a specific generics
                if node.namespace != "Internal":
                    generics_used_by[generic_kind].append(node.kind)
                if not up_to_date:
                    derivations.extend(
                        node_inheritance_handler.inherit_from_interface(node=node, interface=generic_kind_schema)
                    )

            node_inheritance_handler.inherit_sections(node=node, interfaces=generics)

            if len(generic_with_hierarchical_support) > 1:
                raise ValueError(
                    f"{node.kind} Only one generic with hierarchical support is allowed per node {generic_with_hierarchical_support}"
                )
            inheriting_nodes[name] = node.inherit_from
            if up_to_date:
                continue
            if len(generic_with_hierarchical_support) == 1 and node.hierarchy is None:
                hierarchical_generic_kind = generic_with_hierarchical_support[0]
                node.hierarchy = hierarchical_generic_kind
                derivations.append(
                    SchemaDerivation(
                        derived=node_property_value(kind=node.kind, property_name=HIERARCHY_PROPERTY),
                        sources=(
                            node_property_value(kind=hierarchical_generic_kind, property_name=HIERARCHICAL_PROPERTY),
                            inherit_from_value(kind=node.kind, generic_kind=hierarchical_generic_kind),
                        ),
                    )
                )

            self.set(name=name, schema=node)

        # Update all generics with the list of nodes referrencing them.
        for generic_name in self.generics:
            stored_generic = self.get_generic(name=generic_name, duplicate=False)
            used_by = sorted(generics_used_by.get(stored_generic.kind, []))
            if stored_generic.used_by == used_by:
                continue
            generic = self.get_generic(name=generic_name)
            generic.used_by = used_by
            self.set(name=generic_name, schema=generic)

        # A node never reads the `used_by` of its generics, so the hashes stored after that update still hold.
        self._up_to_date_inheritance = {
            name: (self.nodes[name], tuple(self.generics[generic_kind] for generic_kind in inherit_from))
            for name, inherit_from in inheriting_nodes.items()
        }
        return derivations

    def process_branch_support(self) -> None:
        """Set branch support flag on all attributes and relationships if not already defined.

        if either node on a relationship support branch, the relationship must be branch aware.
        """
        for name in self.all_names:
            node = self.get(name=name, duplicate=False)

            generic_fields_map = self._get_generic_fields_map(node_schema=node)

            attrs_to_update: dict[str, BranchSupportType] = {}
            for attr in node.attributes:
                if attr.inherited and attr.name in generic_fields_map:
                    generic_schema, generic_attr = generic_fields_map[attr.name]
                    if attr.branch == generic_schema.branch == generic_attr.branch != node.branch:
                        attrs_to_update[attr.name] = node.branch

                if attr.branch is None:
                    attrs_to_update[attr.name] = node.branch

            rels_to_update: dict[str, BranchSupportType] = {}
            for rel in node.relationships:
                if not rel.inherited and rel.branch is not None:
                    continue
                needs_update = rel.branch is None
                if needs_update is False and rel.inherited and rel.name in generic_fields_map:
                    generic_schema, generic_rel = generic_fields_map[rel.name]
                    if rel.branch == generic_schema.branch == generic_rel.branch != node.branch:
                        needs_update = True
                if needs_update:
                    peer_node = self.get(name=rel.peer, duplicate=False)
                    if node.branch == peer_node.branch:
                        rels_to_update[rel.name] = node.branch
                    elif BranchSupportType.LOCAL in {node.branch, peer_node.branch}:
                        rels_to_update[rel.name] = BranchSupportType.LOCAL
                    else:
                        rels_to_update[rel.name] = BranchSupportType.AWARE

            if not attrs_to_update and not rels_to_update:
                continue

            node = node.duplicate()
            for node_attr in node.attributes:
                if node_attr.name in attrs_to_update:
                    node_attr.branch = attrs_to_update[node_attr.name]
            for node_rel in node.relationships:
                if node_rel.name in rels_to_update:
                    node_rel.branch = rels_to_update[node_rel.name]

            self.set(name=name, schema=node)

    def process_default_values(self) -> list[SchemaDerivation]:
        """Ensure that all attributes with a default value are flagged as optional: True."""
        derivations: list[SchemaDerivation] = []
        for name in self.all_names:
            node = self.get(name=name, duplicate=False)

            attr_names_to_update = [
                attr.name for attr in node.attributes if attr.default_value is not None and not attr.optional
            ]
            if not attr_names_to_update:
                continue

            node = node.duplicate()
            for attr_name in attr_names_to_update:
                attr = node.get_attribute(name=attr_name)
                attr.optional = True
                derivations.append(
                    element_property_derivation(
                        kind=name,
                        path_type=SchemaPathType.ATTRIBUTE,
                        element_name=attr_name,
                        derived_property=OPTIONAL_PROPERTY,
                        source_properties=(DEFAULT_VALUE_PROPERTY,),
                    )
                )

            self.set(name=name, schema=node)
        return derivations

    def process_cardinality_counts(self) -> list[SchemaDerivation]:
        """Ensure that all relationships with a cardinality of ONE have a min_count and max_count of 1."""
        derivations: list[SchemaDerivation] = []
        for name in self.all_names:
            node = self.get(name=name, duplicate=False)

            # Check if this node requires a change before duplicating
            change_required = False
            for rel in node.relationships:
                if rel.cardinality != RelationshipCardinality.ONE:
                    continue
                # Handle default values of RelationshipSchema when cardinality is ONE and set to valid values (1)
                # RelationshipSchema default values 0 for min_count and max_count
                if rel.optional and rel.min_count != 0:
                    change_required = True
                    break
                if rel.optional and rel.max_count != 1:
                    change_required = True
                    break
                if not rel.optional and rel.min_count == 0:
                    change_required = True
                    break
                if not rel.optional and rel.max_count == 0:
                    change_required = True
                    break

            if not change_required:
                continue

            node = node.duplicate()

            for rel in node.relationships:
                if rel.cardinality != RelationshipCardinality.ONE:
                    continue
                counts_before = {MIN_COUNT_PROPERTY: rel.min_count, MAX_COUNT_PROPERTY: rel.max_count}
                # Handle default values of RelationshipSchema when cardinality is ONE and set to valid values (1)
                # RelationshipSchema default values 0 for min_count and max_count
                if rel.optional and rel.min_count != 0:
                    rel.min_count = 0
                if rel.optional and rel.max_count != 1:
                    rel.max_count = 1
                if not rel.optional and rel.min_count == 0:
                    rel.min_count = 1
                if not rel.optional and rel.max_count == 0:
                    rel.max_count = 1
                counts_after = {MIN_COUNT_PROPERTY: rel.min_count, MAX_COUNT_PROPERTY: rel.max_count}
                derivations.extend(
                    element_property_derivation(
                        kind=name,
                        path_type=SchemaPathType.RELATIONSHIP,
                        element_name=rel.name,
                        derived_property=count_name,
                        source_properties=(CARDINALITY_PROPERTY, OPTIONAL_PROPERTY),
                    )
                    for count_name, count_before in counts_before.items()
                    if counts_after[count_name] != count_before
                )

            self.set(name=name, schema=node)
        return derivations

    def process_deprecations(self) -> list[SchemaDerivation]:
        """Mark deprecated attributes and relationships as optional."""
        derivations: list[SchemaDerivation] = []
        for name in self.all_names:
            node = self.get(name=name, duplicate=False)

            # Infrahub ships the nodes of the restricted namespaces, so an operator has nothing to clean up there.
            report_deprecations = node.namespace not in RESTRICTED_NAMESPACES

            change_required = False
            for item in node.attributes + node.relationships:
                if item.is_deprecated:
                    if report_deprecations:
                        log.warning(
                            f"'{item.name}' for '{node.kind}' has been marked as deprecated, remember to clean it up"
                        )
                    if not item.optional:
                        change_required = True

            if not change_required:
                continue

            node = node.duplicate()

            elements: list[tuple[SchemaPathType, AttributeSchema | RelationshipSchema]] = [
                *((SchemaPathType.ATTRIBUTE, attr) for attr in node.attributes),
                *((SchemaPathType.RELATIONSHIP, rel) for rel in node.relationships),
            ]
            for path_type, item in elements:
                if item.is_deprecated and not item.optional:
                    item.optional = True
                    derivations.append(
                        element_property_derivation(
                            kind=name,
                            path_type=path_type,
                            element_name=item.name,
                            derived_property=OPTIONAL_PROPERTY,
                            source_properties=(DEPRECATION_PROPERTY,),
                        )
                    )

            self.set(name=name, schema=node)
        return derivations

    def process_relationships_state(self) -> None:
        for name in self.node_names + self.generic_names_without_templates:
            node = self.get(name=name, duplicate=False)
            if node.id or (not node.id and not node.relationships):
                continue

            filtered_relationships = [
                relationship for relationship in node.relationships if relationship.state != HashableModelState.ABSENT
            ]
            if len(filtered_relationships) == len(node.relationships):
                continue
            updated_node = node.duplicate()
            updated_node.relationships = filtered_relationships
            self.set(name=name, schema=updated_node)

    def process_attributes_state(self) -> None:
        for name in self.node_names + self.generic_names_without_templates:
            node = self.get(name=name, duplicate=False)
            if not node.attributes:
                continue

            filtered_attributes = [
                attribute for attribute in node.attributes if attribute.state != HashableModelState.ABSENT
            ]
            if len(filtered_attributes) == len(node.attributes):
                continue
            updated_node = node.duplicate()
            updated_node.attributes = filtered_attributes
            self.set(name=name, schema=updated_node)

    def process_sections_state(self) -> None:
        for name in self.node_names + self.generic_names_without_templates:
            node = self.get(name=name, duplicate=False)
            sections = [section for section in node.sections if section.state != HashableModelState.ABSENT]
            if len(sections) == len(node.sections):
                continue
            updated_node = node.duplicate()
            updated_node.sections = sections
            self.set(name=name, schema=updated_node)

    def add_details_sections(self) -> None:
        """Put the built-in Details section first in the sections of every kind, in place of any earlier copy."""
        for name in self.all_names:
            node = self.get(name=name, duplicate=False)
            sections = [
                build_details_section(),
                *(
                    section
                    for section in node.sections
                    if not (section.builtin and section.name == DETAILS_SECTION_NAME)
                ),
            ]
            if sections == node.sections:
                continue
            updated_node = node.duplicate()
            updated_node.sections = sections
            self.set(name=name, schema=updated_node)

    def process_dropdown_choices_state(self) -> None:
        """Drop the choices marked absent and reject a dropdown attribute left without any choice.

        Raises:
            ValueError: When a dropdown attribute has no choice left.

        """
        for name in self.node_names + self.generic_names_without_templates:
            node = self.get(name=name, duplicate=False)
            updated_node: MainSchemaTypes | None = None
            for index, attribute in enumerate(node.attributes):
                if attribute.kind != "Dropdown":
                    continue
                choices = [choice for choice in attribute.choices or [] if choice.state != HashableModelState.ABSENT]
                if not choices:
                    raise ValueError(f"Unable to remove the last dropdown on {node.kind} in attribute {attribute.name}")
                if len(choices) == len(attribute.choices or []):
                    continue
                updated_node = updated_node or node.duplicate()
                updated_attribute = updated_node.attributes[index]
                updated_attribute.choices = [
                    choice for choice in updated_attribute.choices or [] if choice.state != HashableModelState.ABSENT
                ]

            if updated_node:
                self.set(name=name, schema=updated_node)

    def process_nodes_state(self, include_stored: bool = False) -> None:
        """Delete the kinds marked absent; a stored kind stays unless `include_stored` is set, because saving the schema deletes it."""
        for name in self.node_names + self.generic_names_without_templates:
            node = self.get(name=name, duplicate=False)
            if node.state == HashableModelState.ABSENT and (include_stored or not node.id):
                self.delete(name=name)

    def _generate_weight_generics(self) -> None:
        """Generate order_weight for all generic schemas."""
        for name in self.generic_names:
            node = self.get(name=name, duplicate=False)
            if node.namespace == "Template":
                continue

            items_to_update = [item for item in node.attributes + node.relationships if not item.order_weight]

            if not items_to_update:
                continue

            node = node.duplicate()
            current_weight = 0
            for item in node.attributes + node.relationships:
                current_weight += 1000
                if not item.order_weight:
                    item.order_weight = current_weight

            self.set(name=name, schema=node)

    def _generate_weight_nodes_profiles(self) -> None:
        """Generate order_weight for all nodes and profiles."""
        for name in self.node_names + self.profile_names:
            node = self.get(name=name, duplicate=False)

            items_to_update = [item for item in node.attributes + node.relationships if not item.order_weight]

            if not items_to_update:
                continue
            node = node.duplicate()

            generic_fields_map = self._get_generic_fields_map(node_schema=node)

            current_weight = 0
            for item in node.attributes + node.relationships:
                current_weight += 1000
                if not item.order_weight:
                    if item.inherited:
                        _, generic_field = generic_fields_map[item.name]
                        if generic_field:
                            item.order_weight = generic_field.order_weight
                    if not item.order_weight:
                        item.order_weight = current_weight

            self.set(name=name, schema=node)

    def _generate_weight_templates(self) -> None:
        """Generate order_weight for all templates.

        The order of the fields for the template must respect the order of the node.
        """
        for name in self.template_names:
            template = self.get(name=name, duplicate=True)
            try:
                node = self.get(name=template.name, duplicate=False)
            except SchemaNotFoundError:
                # An orphaned template is removed when the template schemas are managed
                continue

            node_weights = {
                item.name: item.order_weight
                for item in node.attributes + node.relationships
                if item.order_weight is not None
            }

            for item in template.attributes + template.relationships:
                if item.order_weight:
                    continue
                item.order_weight = node_weights[item.name] + 10000 if item.name in node_weights else None

            self.set(name=name, schema=template)

    def _generate_generics_templates_weight(self) -> None:
        """Generate order_weight for generic templates.

        The order of the fields for the template must respect the order of the node.
        """
        for name in self.generic_names:
            generic_node = self.get(name=name, duplicate=False)
            try:
                template = self.get(name=self._get_object_template_kind(node_kind=generic_node.kind), duplicate=True)
            except SchemaNotFoundError:
                continue

            generic_node_weights = {
                item.name: item.order_weight
                for item in generic_node.attributes + generic_node.relationships
                if item.order_weight is not None
            }

            for item in template.attributes + template.relationships:
                if item.order_weight:
                    continue
                item.order_weight = generic_node_weights.get(item.name)

            self.set(name=template.kind, schema=template)

    def generate_weight(self) -> None:
        self._generate_weight_generics()
        self._generate_weight_nodes_profiles()
        self._generate_weight_templates()
        self._generate_generics_templates_weight()

    def cleanup_inherited_elements(self) -> list[SchemaDerivation]:
        """Mark absent each inherited element that no generic of a node holds, and take its name out of the path properties.

        Returns the path properties that it changes.
        """
        derivations: list[SchemaDerivation] = []
        for name in self.node_names:
            node = self.get_node(name=name, duplicate=False)

            attributes_to_delete = []
            relationships_to_delete = []

            inherited_attribute_names = set(node.attribute_names) - set(node.local_attribute_names)
            inherited_relationship_names = set(node.relationship_names) - set(node.local_relationship_names)
            for item_name in inherited_attribute_names:
                found = False
                for generic_name in node.inherit_from:
                    generic = self.get_generic(name=generic_name, duplicate=False)
                    if item_name in generic.attribute_names:
                        attr = generic.get_attribute(name=item_name)
                        if attr.state != HashableModelState.ABSENT:
                            found = True
                if not found:
                    attributes_to_delete.append(item_name)

            for item_name in inherited_relationship_names:
                found = False
                for generic_name in node.inherit_from:
                    generic = self.get_generic(name=generic_name, duplicate=False)
                    if item_name in generic.relationship_names:
                        rel = generic.get_relationship(name=item_name)
                        if rel.state != HashableModelState.ABSENT:
                            found = True
                if not found:
                    relationships_to_delete.append(item_name)

            # If there is either an attribute or a relationship to delete
            # We clone the node and we set the attribute / relationship as ABSENT,
            # then strip the deleted field names from the schema-path properties
            # (uniqueness_constraints, human_friendly_id, display_labels, order_by)
            # so the node's inherited paths stay consistent with its inherited fields.
            if attributes_to_delete or relationships_to_delete:
                node_copy = self.get_node(name=name, duplicate=True)
                for item_name in attributes_to_delete:
                    attr = node_copy.get_attribute(name=item_name)
                    attr.state = HashableModelState.ABSENT
                for item_name in relationships_to_delete:
                    rel = node_copy.get_relationship(name=item_name)
                    rel.state = HashableModelState.ABSENT
                # Expects that field renames are handled elsewhere
                deleted_field_names = set(attributes_to_delete) | set(relationships_to_delete)
                rewrite = node_copy.rewrite_schema_paths(
                    deleted_field_names=deleted_field_names, renamed_field_name_map={}
                )
                node_copy.set_rewritten_paths(rewrite=rewrite)
                derivations.extend(
                    path_property_derivations(
                        rewrite=rewrite,
                        sources=partial(
                            _removed_inherited_element_sources,
                            node=node,
                            attribute_names=attributes_to_delete,
                            relationship_names=relationships_to_delete,
                        ),
                    )
                )
                self.set(name=name, schema=node_copy)
        return derivations

    def add_groups(self) -> None:
        if not self.has(name=InfrahubKind.GENERICGROUP):
            return

        for node_name in self.all_names:
            schema: MainSchemaTypes = self.get(name=node_name, duplicate=False)
            changed = False

            if isinstance(schema, NodeSchema) and InfrahubKind.GENERICGROUP in schema.inherit_from:
                continue

            if schema.kind in INTERNAL_SCHEMA_NODE_KINDS or schema.kind == InfrahubKind.GENERICGROUP:
                continue

            if schema.kind in {InfrahubKind.LINEAGEOWNER, InfrahubKind.LINEAGESOURCE}:
                continue

            if "member_of_groups" not in schema.relationship_names:
                if not changed:
                    schema = schema.duplicate()
                    changed = True
                schema.relationships.append(
                    RelationshipSchema(
                        name="member_of_groups",
                        identifier="group_member",
                        peer=InfrahubKind.GENERICGROUP,
                        kind=RelationshipKind.GROUP,
                        cardinality=RelationshipCardinality.MANY,
                        branch=BranchSupportType.AWARE,
                    )
                )

            if "subscriber_of_groups" not in schema.relationship_names:
                if not changed:
                    schema = schema.duplicate()
                    changed = True
                schema.relationships.append(
                    RelationshipSchema(
                        name="subscriber_of_groups",
                        identifier="group_subscriber",
                        peer=InfrahubKind.GENERICGROUP,
                        kind=RelationshipKind.GROUP,
                        cardinality=RelationshipCardinality.MANY,
                        branch=BranchSupportType.AWARE,
                    )
                )

            # On auto-generated templates, also expose template-side fields whose peers drive instance group membership at template application time
            if isinstance(schema, TemplateSchema):
                schema, changed = self._add_template_group_for_instances_relationships(
                    schema=schema, schema_duplicated=changed
                )

            if changed:
                self.set(name=node_name, schema=schema)

    def _add_template_group_for_instances_relationships(
        self, schema: MainSchemaTypes, schema_duplicated: bool
    ) -> tuple[MainSchemaTypes, bool]:
        """Append `member_of_groups_for_instances` / `subscriber_of_groups_for_instances` on a template.

        These are generic relationships using distinct identifiers so adding peers does not put the template object
        into a group.

        `schema_duplicated` reflects whether the caller has already duplicated `schema`. The helper duplicates on
        first mutation if needed and returns the updated state so the caller knows whether anything was changed.
        """
        for rel_name, identifier in (
            ("member_of_groups_for_instances", "template_group_member_for_instances"),
            ("subscriber_of_groups_for_instances", "template_group_subscriber_for_instances"),
        ):
            if rel_name in schema.relationship_names:
                continue
            if not schema_duplicated:
                schema = schema.duplicate()
                schema_duplicated = True
            schema.relationships.append(
                RelationshipSchema(
                    name=rel_name,
                    identifier=identifier,
                    peer=InfrahubKind.GENERICGROUP,
                    kind=RelationshipKind.GENERIC,
                    cardinality=RelationshipCardinality.MANY,
                    optional=True,
                    branch=BranchSupportType.AWARE,
                )
            )
        return schema, schema_duplicated

    def _get_hierarchy_child_rel(self, peer: str, hierarchical: str | None, read_only: bool) -> RelationshipSchema:
        return RelationshipSchema(
            name="children",
            identifier=PARENT_CHILD_IDENTIFIER,
            peer=peer,
            kind=RelationshipKind.HIERARCHY,
            cardinality=RelationshipCardinality.MANY,
            branch=BranchSupportType.AWARE,
            direction=RelationshipDirection.INBOUND,
            hierarchical=hierarchical,
            read_only=read_only,
        )

    def _get_hierarchy_parent_rel(
        self, peer: str, hierarchical: str | None, read_only: bool, optional: bool
    ) -> RelationshipSchema:
        return RelationshipSchema(
            name="parent",
            identifier=PARENT_CHILD_IDENTIFIER,
            peer=peer,
            kind=RelationshipKind.HIERARCHY,
            cardinality=RelationshipCardinality.ONE,
            min_count=0 if optional else 1,
            max_count=1,
            branch=BranchSupportType.AWARE,
            direction=RelationshipDirection.OUTBOUND,
            hierarchical=hierarchical,
            read_only=read_only,
            optional=optional,
        )

    def add_hierarchy_generic(self) -> list[SchemaDerivation]:
        """Add the `parent` and `children` relationships to each hierarchical generic, and return the ones it adds."""
        derivations: list[SchemaDerivation] = []
        for generic_name in self.generics:
            generic = self.get_generic(name=generic_name, duplicate=False)

            if not generic.hierarchical:
                continue

            generic = generic.duplicate()
            read_only = generic.kind == InfrahubKind.IPPREFIX
            hierarchical_value = node_property_value(kind=generic_name, property_name=HIERARCHICAL_PROPERTY)

            if "parent" not in generic.relationship_names:
                generic.relationships.append(
                    self._get_hierarchy_parent_rel(
                        peer=generic_name, hierarchical=generic_name, read_only=read_only, optional=True
                    )
                )
                derivations.append(
                    SchemaDerivation(
                        derived=relationship_value(kind=generic_name, relationship_name=HierarchySide.PARENT.value),
                        sources=(hierarchical_value,),
                    )
                )
            if "children" not in generic.relationship_names:
                generic.relationships.append(
                    self._get_hierarchy_child_rel(peer=generic_name, hierarchical=generic_name, read_only=read_only)
                )
                derivations.append(
                    SchemaDerivation(
                        derived=relationship_value(kind=generic_name, relationship_name=HierarchySide.CHILDREN.value),
                        sources=(hierarchical_value,),
                    )
                )

            self.set(name=generic_name, schema=generic)
        return derivations

    def add_hierarchy_node(self) -> list[SchemaDerivation]:
        """Add or update the `parent` and `children` relationships of each node in a hierarchy.

        Returns the relationships it adds and the `peer` it changes, from `parent` or `children` and `hierarchy` of the
        node.
        """
        derivations: list[SchemaDerivation] = []
        for node_name in self.nodes:
            node = self.get_node(name=node_name, duplicate=False)

            if node.parent is None and node.children is None:
                continue

            node = node.duplicate()
            read_only = InfrahubKind.IPPREFIX in node.inherit_from
            hierarchy_value = node_property_value(kind=node_name, property_name=HIERARCHY_PROPERTY)

            parent_peer = node.parent or node.hierarchy
            if parent_peer is not None:
                parent_sources = (node_property_value(kind=node_name, property_name=PARENT_PROPERTY), hierarchy_value)
                if "parent" not in node.relationship_names:
                    node.relationships.append(
                        self._get_hierarchy_parent_rel(
                            peer=parent_peer,
                            hierarchical=node.hierarchy,
                            read_only=read_only,
                            optional=parent_peer in [node_name] + self.generic_names,
                        )
                    )
                    derivations.append(
                        SchemaDerivation(
                            derived=relationship_value(kind=node_name, relationship_name=HierarchySide.PARENT.value),
                            sources=parent_sources,
                        )
                    )
                else:
                    parent_rel = node.get_relationship(name="parent")
                    if parent_rel.peer != parent_peer:
                        parent_rel.peer = parent_peer
                        derivations.append(
                            SchemaDerivation(
                                derived=relationship_value(
                                    kind=node_name,
                                    relationship_name=HierarchySide.PARENT.value,
                                    property_name=PEER_PROPERTY,
                                ),
                                sources=parent_sources,
                            )
                        )

            children_peer = node.children or node.hierarchy
            if children_peer is not None:
                children_sources = (
                    node_property_value(kind=node_name, property_name=CHILDREN_PROPERTY),
                    hierarchy_value,
                )
                if "children" not in node.relationship_names:
                    node.relationships.append(
                        self._get_hierarchy_child_rel(
                            peer=children_peer, hierarchical=node.hierarchy, read_only=read_only
                        )
                    )
                    derivations.append(
                        SchemaDerivation(
                            derived=relationship_value(kind=node_name, relationship_name=HierarchySide.CHILDREN.value),
                            sources=children_sources,
                        )
                    )
                else:
                    children_rel = node.get_relationship(name="children")
                    if children_rel.peer != children_peer:
                        children_rel.peer = children_peer
                        derivations.append(
                            SchemaDerivation(
                                derived=relationship_value(
                                    kind=node_name,
                                    relationship_name=HierarchySide.CHILDREN.value,
                                    property_name=PEER_PROPERTY,
                                ),
                                sources=children_sources,
                            )
                        )

            self.set(name=node_name, schema=node)
        return derivations

    def add_relationships_to_profile(self, profile: ProfileSchema, node: NodeSchema | GenericSchema) -> None:
        # Remove previous relationships to account for new ones
        profile.relationships = [r for r in profile.relationships if r.kind == RelationshipKind.PROFILE]

        for relationship in node.relationships:
            if not relationship.support_profiles:
                continue

            # Ignore relationship if it is part of a uniqueness constraint
            ignore_relationship = False
            for constraint in node.uniqueness_constraints or []:
                if relationship.name in constraint:
                    ignore_relationship = True
                    break
            if ignore_relationship:
                continue

            identifier = (
                f"profile_{relationship.identifier}"
                if relationship.identifier
                else self._generate_identifier_string(profile.kind, relationship.peer)
            )

            profile.relationships.append(
                RelationshipSchema(
                    name=relationship.name,
                    peer=relationship.peer,
                    kind=relationship.kind,
                    cardinality=relationship.cardinality,
                    direction=relationship.direction,
                    branch=relationship.branch,
                    identifier=identifier,
                    min_count=relationship.min_count,
                    max_count=relationship.max_count,
                    label=relationship.label,
                    order_weight=relationship.order_weight,
                    section=relationship.section,
                    inherited=False,
                )
            )

    def manage_profile_schemas(self) -> None:
        if not self.has(name=InfrahubKind.PROFILE):
            # TODO: This logic is actually only for testing purposes as since 1.0.9 CoreProfile is loaded in db.
            #  Ideally, we would remove this and instead load CoreProfile properly within tests.
            self.set(name=core_profile_schema_definition.kind, schema=core_profile_schema_definition)

        profile_schema_kinds = set()
        for node_name in self.node_names + self.generic_names_without_templates:
            node = self.get_node_or_generic_schema(name=node_name, duplicate=False)
            if (
                (node.namespace in RESTRICTED_NAMESPACES and node.namespace != "Builtin")
                or not node.generate_profile
                or node.state == HashableModelState.ABSENT
            ):
                with contextlib.suppress(SchemaNotFoundError):
                    self.delete(name=self._get_profile_kind(node_kind=node.kind))
                continue

            profile = self.generate_profile_from_node(node=node)
            self.add_relationships_to_profile(profile=profile, node=node)
            self.set(name=profile.kind, schema=profile)
            profile_schema_kinds.add(profile.kind)

        for previous_profile in list(self.profiles.keys()):
            # Ensure that we remove previous profile schemas if a node has been renamed
            if previous_profile not in profile_schema_kinds:
                self.delete(name=previous_profile)

        if not profile_schema_kinds:
            return

        # Update used_by list for CoreProfile and CoreNode
        core_profile_schema = self.get(name=InfrahubKind.PROFILE, duplicate=False)
        current_used_by_profile = set(core_profile_schema.used_by)
        new_used_by_profile = profile_schema_kinds - current_used_by_profile

        if new_used_by_profile:
            core_profile_schema = self.get(name=InfrahubKind.PROFILE, duplicate=True)
            core_profile_schema.used_by = sorted(profile_schema_kinds)
            self.set(name=InfrahubKind.PROFILE, schema=core_profile_schema)

        if self.has(name=InfrahubKind.NODE):
            core_node_schema = self.get(name=InfrahubKind.NODE, duplicate=False)
            current_used_by_node = set(core_node_schema.used_by)
            new_used_by_node = profile_schema_kinds - current_used_by_node

            if new_used_by_node:
                core_node_schema = self.get(name=InfrahubKind.NODE, duplicate=True)
                updated_used_by_node = set(chain(profile_schema_kinds, set(core_node_schema.used_by)))
                core_node_schema.used_by = sorted(updated_used_by_node)
                self.set(name=InfrahubKind.NODE, schema=core_node_schema)

    def manage_profile_relationships(self) -> None:
        for node_name in self.node_names + self.generic_names:
            node = self.get(name=node_name, duplicate=False)

            if (
                node.namespace in RESTRICTED_NAMESPACES
                and node.namespace != "Builtin"
                and node.kind
                not in {
                    InfrahubKind.IPRANGEAVAILABLE,
                    InfrahubKind.IPPREFIXAVAILABLE,
                }
            ):
                continue

            # Add relationship between node and profile
            if PROFILES_RELATIONSHIP_NAME not in node.relationship_names:
                node_schema = self.get(name=node_name, duplicate=True)

                node_schema.relationships.append(RelationshipSchema(**profiles_rel_settings))
                self.set(name=node_name, schema=node_schema)
            else:
                has_changes: bool = False
                rel_profiles = node.get_relationship(name=PROFILES_RELATIONSHIP_NAME)
                for name, value in profiles_rel_settings.items():
                    if getattr(rel_profiles, name) != value:
                        has_changes = True

                if not has_changes:
                    continue

                node_schema = self.get(name=node_name, duplicate=True)
                rel_profiles = node_schema.get_relationship(name=PROFILES_RELATIONSHIP_NAME)
                for name, value in profiles_rel_settings.items():
                    if getattr(rel_profiles, name) != value:
                        setattr(rel_profiles, name, value)

                self.set(name=node_name, schema=node_schema)

    def _get_profile_kind(self, node_kind: str) -> str:
        return get_profile_kind(node_kind=node_kind)

    def generate_profile_from_node(self, node: NodeSchema | GenericSchema) -> ProfileSchema:
        core_profile_schema = self.get(name=InfrahubKind.PROFILE, duplicate=False)
        core_name_attr = core_profile_schema.get_attribute(name="profile_name")
        name_attr_schema_class = get_attribute_schema_class_for_kind(kind=core_name_attr.kind)
        profile_name_attr = name_attr_schema_class(
            **core_name_attr.model_dump(exclude={"id", "inherited"}),
        )
        profile_name_attr.branch = node.branch
        profile_name_attr.section = PROFILE_SECTION_NAME
        core_priority_attr = core_profile_schema.get_attribute(name="profile_priority")
        priority_attr_schema_class = get_attribute_schema_class_for_kind(kind=core_priority_attr.kind)
        profile_priority_attr = priority_attr_schema_class(
            **core_priority_attr.model_dump(exclude={"id", "inherited"}),
        )
        profile_priority_attr.branch = node.branch
        profile_priority_attr.section = PROFILE_SECTION_NAME
        profile = ProfileSchema(
            name=node.kind,
            namespace="Profile",
            label=f"Profile {node.label}",
            description=f"Profile for {node.kind}",
            branch=node.branch,
            include_in_menu=False,
            display_label="profile_name__value",
            inherit_from=[InfrahubKind.LINEAGESOURCE, InfrahubKind.PROFILE, InfrahubKind.NODE],
            human_friendly_id=["profile_name__value"],
            default_filter="profile_name__value",
            sections=[
                SectionSchema(
                    name=PROFILE_SECTION_NAME,
                    label=PROFILE_SECTION_LABEL,
                    order_weight=PROFILE_SECTION_ORDER_WEIGHT,
                    collapsible=False,
                    builtin=True,
                ),
                *self._copy_sections(node=node),
            ],
            attributes=[profile_name_attr, profile_priority_attr],
            relationships=[
                RelationshipSchema(
                    name="related_nodes",
                    identifier=PROFILE_NODE_RELATIONSHIP_IDENTIFIER,
                    peer=node.kind,
                    kind=RelationshipKind.PROFILE,
                    cardinality=RelationshipCardinality.MANY,
                    branch=BranchSupportType.AWARE,
                )
            ],
        )
        if f"Template{node.kind}" in self.all_names:
            template = self.get(name=f"Template{node.kind}", duplicate=False)
            profile.relationships.append(
                RelationshipSchema(
                    name="related_templates",
                    identifier=PROFILE_TEMPLATE_RELATIONSHIP_IDENTIFIER,
                    peer=template.kind,
                    kind=RelationshipKind.PROFILE,
                    cardinality=RelationshipCardinality.MANY,
                    branch=BranchSupportType.AWARE,
                )
            )

        for node_attr in node.attributes:
            if not node.check_if_attr_supports_profiles(attribute_schema=node_attr):
                continue
            attr_schema_class = get_attribute_schema_class_for_kind(kind=node_attr.kind)
            attr = attr_schema_class(
                optional=True,
                **node_attr.model_dump(exclude={"id", "unique", "optional", "read_only", "default_value", "inherited"}),
            )
            profile.attributes.append(attr)

        return profile

    def _copy_sections(self, node: NodeSchema | GenericSchema) -> list[SectionSchema]:
        return [
            SectionSchema(**section.model_dump(exclude={"inherited"}))
            for section in node.sections
            if not section.builtin
        ]

    def _get_object_template_kind(self, node_kind: str) -> str:
        return get_object_template_kind(node_kind=node_kind)

    def manage_object_template_relationships(self) -> list[SchemaDerivation]:
        """Add an `object_template` relationship to all nodes that can be created from object templates.

        This relationship allows to record from which template an object has been created. Returns the relationships
        it adds and the `peer` it sets on an existing one; it resets the other settings to constants.
        """
        derivations: list[SchemaDerivation] = []
        for node_name in self.node_names:
            node = self.get(name=node_name, duplicate=False)

            if (
                node.namespace in RESTRICTED_NAMESPACES
                or not node.generate_template
                or node.state == HashableModelState.ABSENT
            ):
                continue

            template_rel_settings: dict[str, Any] = {
                "name": OBJECT_TEMPLATE_RELATIONSHIP_NAME,
                "identifier": "node__objecttemplate",
                "peer": self._get_object_template_kind(node.kind),
                "kind": RelationshipKind.TEMPLATE,
                "cardinality": RelationshipCardinality.ONE,
                "branch": BranchSupportType.AWARE,
                "order_weight": 1,
                "max_count": 1,
                "min_count": 0,
            }

            # Add relationship between node and template
            if OBJECT_TEMPLATE_RELATIONSHIP_NAME not in node.relationship_names:
                node_schema = self.get(name=node_name, duplicate=True)

                node_schema.relationships.append(RelationshipSchema(**template_rel_settings))
                self.set(name=node_name, schema=node_schema)
                derivations.append(
                    SchemaDerivation(
                        derived=relationship_value(kind=node_name, relationship_name=OBJECT_TEMPLATE_RELATIONSHIP_NAME),
                        sources=(node_property_value(kind=node_name, property_name=GENERATE_TEMPLATE_PROPERTY),),
                    )
                )
            else:
                has_changes: bool = False
                rel_template = node.get_relationship(name=OBJECT_TEMPLATE_RELATIONSHIP_NAME)
                for name, value in template_rel_settings.items():
                    if getattr(rel_template, name) != value:
                        has_changes = True

                if not has_changes:
                    continue

                if rel_template.peer != template_rel_settings["peer"]:
                    derivations.append(
                        SchemaDerivation(
                            derived=relationship_value(
                                kind=node_name,
                                relationship_name=OBJECT_TEMPLATE_RELATIONSHIP_NAME,
                                property_name=PEER_PROPERTY,
                            ),
                            sources=tuple(
                                node_property_value(kind=node_name, property_name=property_name)
                                for property_name in SCHEMA_KIND_NAME_PROPERTIES
                            ),
                        )
                    )

                node_schema = self.get(name=node_name, duplicate=True)
                rel_template = node_schema.get_relationship(name=OBJECT_TEMPLATE_RELATIONSHIP_NAME)
                for name, value in template_rel_settings.items():
                    if getattr(rel_template, name) != value:
                        setattr(rel_template, name, value)

                self.set(name=node_name, schema=node_schema)
        return derivations

    def _create_attribute_resource_pool_relationship(self, attr: AttributeSchema) -> RelationshipSchema | None:
        """Create a resource pool relationship for a Number attribute on a template.

        When a Number attribute supports templates, this creates a corresponding relationship
        to CoreNumberPool so the template can reference a pool for allocation.

        Args:
            attr: The attribute schema from the original node

        Returns:
            A RelationshipSchema for the resource pool relationship, or None if not applicable

        """
        if attr.kind != "Number" or not attr.support_templates:
            return None

        pool_rel_name = f"{attr.name}{RESOURCE_POOL_REL_SUFFIX}"
        pool_identifier = f"{attr.name}{RESOURCE_POOL_REL_SUFFIX}".lower()
        pool_label = attr.name.replace("_", " ").title() + " from Resource Pool"

        return RelationshipSchema(
            name=pool_rel_name,
            peer=InfrahubKind.NUMBERPOOL,
            description=f"Generated relationship for using a resource pool on the '{attr.name}' attribute",
            kind=RelationshipKind.GENERIC,
            optional=True,
            cardinality=RelationshipCardinality.ONE,
            direction=RelationshipDirection.OUTBOUND,
            branch=attr.branch,
            identifier=pool_identifier,
            label=pool_label,
            inherited=attr.inherited,
        )

    def _create_resource_pool_relationship(self, relationship: RelationshipSchema) -> RelationshipSchema | None:
        """Create a resource pool relationship for IP address or prefix relationships.

        When a relationship points to a schema that inherits from BuiltinIPAddress or BuiltinIPPrefix,
        this method creates a corresponding relationship to the appropriate resource pool
        (CoreIPAddressPool or CoreIPPrefixPool).

        Args:
            relationship: The original relationship schema

        Returns:
            A RelationshipSchema for the resource pool relationship, or None if not applicable

        """
        peer_schema = self.get_node_or_generic_schema(name=relationship.peer, duplicate=False)

        pool_peer = None
        if isinstance(peer_schema, GenericSchema):
            if peer_schema.kind == InfrahubKind.IPADDRESS:
                pool_peer = InfrahubKind.IPADDRESSPOOL
            elif peer_schema.kind == InfrahubKind.IPPREFIX:
                pool_peer = InfrahubKind.IPPREFIXPOOL
        elif isinstance(peer_schema, NodeSchema):
            if peer_schema.is_ip_address:
                pool_peer = InfrahubKind.IPADDRESSPOOL
            elif peer_schema.is_ip_prefix:
                pool_peer = InfrahubKind.IPPREFIXPOOL

        if not pool_peer:
            return None

        pool_rel_name = f"{relationship.name}{RESOURCE_POOL_REL_SUFFIX}"
        pool_identifier = f"{relationship.get_identifier()}{RESOURCE_POOL_REL_SUFFIX}".lower()
        pool_label = relationship.name.title().replace("_", " ") + " from Resource Pool"

        return RelationshipSchema(
            name=pool_rel_name,
            peer=pool_peer,
            description=f"Generated relationship for using a resource pool on the '{relationship.name}' relationship",
            kind=RelationshipKind.GENERIC,
            optional=True,
            cardinality=RelationshipCardinality.ONE,
            direction=relationship.direction,
            branch=relationship.branch,
            identifier=pool_identifier,
            label=pool_label,
            inherited=relationship.inherited,
        )

    def add_relationships_to_template(self, node: NodeSchema | GenericSchema) -> None:
        template_schema = self.get(name=self._get_object_template_kind(node_kind=node.kind), duplicate=True)

        # Remove previous relationships to account for new ones
        template_schema.relationships = [
            r for r in template_schema.relationships if r.kind == RelationshipKind.TEMPLATE
        ]
        # Tell if the user explicitely requested this template
        is_autogenerated_subtemplate = isinstance(node, GenericSchema) or not node.generate_template

        for relationship in node.relationships:
            if relationship.peer in {InfrahubKind.GENERICGROUP, InfrahubKind.PROFILE} or relationship.kind not in {
                RelationshipKind.COMPONENT,
                RelationshipKind.PARENT,
                RelationshipKind.ATTRIBUTE,
                RelationshipKind.GENERIC,
            }:
                continue

            rel_template_peer = (
                relationship.peer
                if relationship.kind in {RelationshipKind.ATTRIBUTE, RelationshipKind.GENERIC}
                or relationship.peer in SUBTEMPLATE_EXCLUDED_KINDS
                else self._get_object_template_kind(node_kind=relationship.peer)
            )

            is_optional = (
                relationship.optional if is_autogenerated_subtemplate else relationship.kind != RelationshipKind.PARENT
            )
            identifier = (
                f"template_{relationship.identifier}"
                if relationship.identifier
                else self._generate_identifier_string(template_schema.kind, rel_template_peer)
            )
            label = (
                f"{relationship.name} template".title()
                if relationship.kind in {RelationshipKind.COMPONENT, RelationshipKind.PARENT}
                else relationship.name.title()
            )

            template_schema.relationships.append(
                RelationshipSchema(
                    name=relationship.name,
                    peer=rel_template_peer,
                    kind=relationship.kind,
                    optional=is_optional,
                    cardinality=relationship.cardinality,
                    direction=relationship.direction,
                    branch=relationship.branch,
                    identifier=identifier,
                    min_count=relationship.min_count,
                    max_count=relationship.max_count,
                    label=label,
                    section=relationship.section,
                    inherited=relationship.inherited,
                )
            )

            # Add resource pool relationship if the peer schema is eligible
            pool_relationship = self._create_resource_pool_relationship(relationship)
            if pool_relationship:
                template_schema.relationships.append(pool_relationship)

            parent_hfid = f"{relationship.name}__template_name__value"
            if not isinstance(template_schema, GenericSchema) and relationship.kind == RelationshipKind.PARENT:
                human_friendly_id = template_schema.human_friendly_id
                if human_friendly_id is None:
                    raise ValueError(f"{template_schema.kind} has no human_friendly_id")
                if parent_hfid not in human_friendly_id:
                    uniqueness_constraints = template_schema.uniqueness_constraints
                    if not uniqueness_constraints:
                        raise ValueError(f"{template_schema.kind} has no uniqueness_constraints")
                    template_schema.human_friendly_id = [parent_hfid, *human_friendly_id]
                    uniqueness_constraints[0].append(relationship.name)

        # Add resource pool relationships for eligible attributes (e.g., Number → CoreNumberPool)
        for node_attr in node.attributes:
            attr_pool_relationship = self._create_attribute_resource_pool_relationship(attr=node_attr)
            if attr_pool_relationship:
                template_schema.relationships.append(attr_pool_relationship)

        parent_generates_profile = isinstance(node, NodeSchema) and any(
            getattr(self.get(name=kind, duplicate=False), "generate_profile", False)
            for kind in node.inherit_from
            if self.has(name=kind)
        )
        if (
            getattr(node, "generate_profile", False) or parent_generates_profile
        ) and PROFILES_RELATIONSHIP_NAME not in [r.name for r in template_schema.relationships]:
            settings = dict(profiles_rel_settings)
            settings["identifier"] = PROFILE_TEMPLATE_RELATIONSHIP_IDENTIFIER
            template_schema.relationships.append(RelationshipSchema(**settings))

        self.set(name=template_schema.kind, schema=template_schema)

    def generate_object_template_from_node(
        self, node: NodeSchema | GenericSchema, need_templates: set[NodeSchema | GenericSchema]
    ) -> TemplateSchema | GenericSchema:
        # Tell if the user explicitely requested this template
        is_autogenerated_subtemplate = isinstance(node, GenericSchema) or not node.generate_template

        core_template_schema = (
            self.get(name=InfrahubKind.OBJECTCOMPONENTTEMPLATE, duplicate=False)
            if is_autogenerated_subtemplate
            else self.get(name=InfrahubKind.OBJECTTEMPLATE, duplicate=False)
        )
        core_name_attr = core_template_schema.get_attribute(name=OBJECT_TEMPLATE_NAME_ATTR)
        name_attr_schema_class = get_attribute_schema_class_for_kind(kind=core_name_attr.kind)
        template_name_attr = name_attr_schema_class(**core_name_attr.model_dump(exclude={"id", "inherited"}))
        template_name_attr.branch = node.branch
        template_name_attr.section = TEMPLATE_SECTION_NAME
        template_sections = [
            SectionSchema(
                name=TEMPLATE_SECTION_NAME,
                label=TEMPLATE_SECTION_LABEL,
                order_weight=TEMPLATE_SECTION_ORDER_WEIGHT,
                collapsible=False,
                builtin=True,
            ),
            *self._copy_sections(node=node),
        ]

        template: TemplateSchema | GenericSchema
        need_template_kinds = [n.kind for n in need_templates]

        if node.is_generic_schema:
            template = GenericSchema(
                name=node.kind,
                namespace="Template",
                label=f"Generic object template {node.label}",
                description=f"Generic object template for generic {node.kind}",
                generate_profile=False,
                branch=node.branch,
                include_in_menu=False,
                display_label="template_name__value",
                human_friendly_id=["template_name__value"],
                sections=template_sections,
                attributes=[template_name_attr],
            )

            for used in node.used_by:
                if used in need_template_kinds:
                    template.used_by.append(self._get_object_template_kind(node_kind=used))
        else:
            template = TemplateSchema(
                name=node.kind,
                namespace="Template",
                label=f"Object template {node.label}",
                description=f"Object template for {node.kind}",
                branch=node.branch,
                include_in_menu=False,
                display_label="template_name__value",
                human_friendly_id=["template_name__value"],
                uniqueness_constraints=[["template_name__value"]],
                inherit_from=[InfrahubKind.LINEAGESOURCE, InfrahubKind.NODE, core_template_schema.kind],
                sections=template_sections,
                attributes=[template_name_attr],
                relationships=[
                    RelationshipSchema(
                        name="related_nodes",
                        identifier="node__objecttemplate",
                        peer=node.kind,
                        kind=RelationshipKind.TEMPLATE,
                        cardinality=RelationshipCardinality.MANY,
                        branch=BranchSupportType.AWARE,
                    )
                ],
            )

            for inherited in node.inherit_from:
                if inherited in need_template_kinds:
                    template.inherit_from.append(self._get_object_template_kind(node_kind=inherited))

        for node_attr in node.attributes:
            if not node_attr.support_templates:
                continue

            attr_schema_class = get_attribute_schema_class_for_kind(kind=node_attr.kind)
            attr = attr_schema_class(
                optional=node_attr.optional if is_autogenerated_subtemplate else True,
                **node_attr.model_dump(exclude={"id", "unique", "optional", "read_only", "order_weight"}),
            )
            template.attributes.append(attr)

        return template

    def identify_required_object_templates(
        self, node_schema: NodeSchema | GenericSchema, identified: set[NodeSchema | GenericSchema]
    ) -> set[NodeSchema]:
        """Identify all templates required to turn a given node into a template."""
        if (
            node_schema in identified
            or node_schema.state == HashableModelState.ABSENT
            or node_schema.kind in SUBTEMPLATE_EXCLUDED_KINDS
        ):
            return identified

        identified.add(node_schema)

        if isinstance(node_schema, NodeSchema):
            identified.update(
                [
                    schema
                    for schema in (self.get(name=kind, duplicate=False) for kind in node_schema.inherit_from)
                    if isinstance(schema, NodeSchema | GenericSchema) and schema.kind not in SUBTEMPLATE_EXCLUDED_KINDS
                ]
            )

        for relationship in node_schema.relationships:
            if (
                relationship.peer in {InfrahubKind.GENERICGROUP, InfrahubKind.PROFILE}
                or (
                    isinstance(node_schema, NodeSchema)
                    and relationship.kind == RelationshipKind.PARENT
                    and node_schema.generate_template
                )
                or relationship.kind not in {RelationshipKind.PARENT, RelationshipKind.COMPONENT}
            ):
                continue

            peer_schema = self.get_node_or_generic_schema(name=relationship.peer, duplicate=False)
            if peer_schema in identified:
                continue
            # In a context of a generic, we won't be able to create objects out of it, so any kind of nodes implementing the generic is a valid
            # option, we therefore need to have a template for each of those nodes
            if (
                isinstance(peer_schema, GenericSchema)
                and peer_schema.used_by
                and (
                    relationship.kind != RelationshipKind.PARENT
                    or not any(u in [i.kind for i in identified] for u in peer_schema.used_by)
                )
            ):
                for used_by in peer_schema.used_by:
                    identified |= self.identify_required_object_templates(
                        node_schema=self.get_node(name=used_by, duplicate=False), identified=identified
                    )

            identified |= self.identify_required_object_templates(node_schema=peer_schema, identified=identified)

        return identified

    def _object_template_removal_sources(self, node: NodeSchema) -> tuple[SchemaValueRef, ...]:
        reasons = (
            (
                node.namespace in RESTRICTED_NAMESPACES,
                node_property_value(kind=node.kind, property_name=SCHEMA_KIND_NAMESPACE_PROPERTY),
            ),
            (
                not node.generate_template,
                node_property_value(kind=node.kind, property_name=GENERATE_TEMPLATE_PROPERTY),
            ),
            (node.state == HashableModelState.ABSENT, SchemaValueRef(kind=node.kind, path_type=SchemaPathType.NODE)),
        )
        return tuple(value for applies, value in reasons if applies)

    def manage_object_template_schemas(self) -> list[SchemaDerivation]:
        """Generate the template kinds that the nodes need and delete the others, and return the relationships it removes."""
        derivations: list[SchemaDerivation] = []
        need_templates: set[NodeSchema | GenericSchema] = set()
        template_schema_kinds: set[str] = set()

        for node_name in self.node_names:
            node = self.get_node(name=node_name, duplicate=False)

            # Delete old object templates if schemas were removed
            if (
                node.namespace in RESTRICTED_NAMESPACES
                or not node.generate_template
                or node.state == HashableModelState.ABSENT
            ):
                try:
                    if any(r.name == OBJECT_TEMPLATE_RELATIONSHIP_NAME for r in node.relationships):
                        node = self.get_node(name=node_name, duplicate=True)
                        node.relationships = [
                            r for r in node.relationships if r.name != OBJECT_TEMPLATE_RELATIONSHIP_NAME
                        ]
                        self.set(name=node_name, schema=node)
                        derivations.append(
                            SchemaDerivation(
                                derived=relationship_value(
                                    kind=node.kind, relationship_name=OBJECT_TEMPLATE_RELATIONSHIP_NAME
                                ),
                                sources=self._object_template_removal_sources(node=node),
                            )
                        )
                    self.delete(name=self._get_object_template_kind(node_kind=node.kind))
                except SchemaNotFoundError:
                    ...
                continue

            need_templates |= self.identify_required_object_templates(node_schema=node, identified=need_templates)

        # Generate templates with their attributes
        for node in need_templates:
            template = self.generate_object_template_from_node(node=node, need_templates=need_templates)
            self.set(name=template.kind, schema=template)
            template_schema_kinds.add(template.kind)

        # Go back on templates and add relationships to them
        for node in need_templates:
            self.add_relationships_to_template(node=node)

        for previous_template in list(self.templates.keys()):
            # Ensure that we remove previous object template schemas if a node has been renamed
            if previous_template not in template_schema_kinds:
                self.delete(name=previous_template)

        if not template_schema_kinds:
            return derivations

        core_template_schema = self.get(name=InfrahubKind.OBJECTTEMPLATE, duplicate=False)
        current_used_by_template = set(core_template_schema.used_by)
        new_used_by_template = template_schema_kinds - current_used_by_template

        if new_used_by_template:
            core_template_schema = self.get(name=InfrahubKind.OBJECTTEMPLATE, duplicate=True)
            core_template_schema.used_by = sorted(template_schema_kinds)
            self.set(name=InfrahubKind.OBJECTTEMPLATE, schema=core_template_schema)

        if self.has(name=InfrahubKind.NODE):
            core_node_schema = self.get(name=InfrahubKind.NODE, duplicate=False)
            current_used_by_node = set(core_node_schema.used_by)
            new_used_by_node = template_schema_kinds - current_used_by_node

            if new_used_by_node:
                core_node_schema = self.get(name=InfrahubKind.NODE, duplicate=True)
                updated_used_by_node = set(chain(template_schema_kinds, set(core_node_schema.used_by)))
                core_node_schema.used_by = sorted(updated_used_by_node)
                self.set(name=InfrahubKind.NODE, schema=core_node_schema)
        return derivations
