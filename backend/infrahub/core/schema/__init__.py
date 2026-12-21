from __future__ import annotations

import uuid
from enum import Enum
from typing import Any

from infrahub_sdk.utils import deep_merge_dict
from pydantic import BaseModel, ConfigDict, Field

from infrahub.core.constants import RESTRICTED_NAMESPACES
from infrahub.core.constants.schema import RESOURCE_POOL_REL_SUFFIX
from infrahub.core.models import HashableModel
from infrahub.core.utils import parse_node_kind
from infrahub.exceptions import SchemaNotFoundError

from .attribute_parameters import NumberPoolParameters
from .attribute_schema import AttributeSchema
from .basenode_schema import AttributePathParsingError, BaseNodeSchema, SchemaAttributePath, SchemaAttributePathValue
from .container import ContainerSchema
from .definitions.core import core_models
from .definitions.internal import internal
from .dropdown import DropdownChoice
from .generic_schema import GenericSchema
from .node_schema import NodeSchema
from .profile_schema import ProfileSchema
from .relationship_schema import RelationshipSchema
from .template_schema import TemplateSchema

NonGenericSchemaTypes = NodeSchema | ProfileSchema | TemplateSchema
MainSchemaTypes = NonGenericSchemaTypes | GenericSchema


# -----------------------------------------------------
# Extensions
#  For the initial implementation its possible to add attribute and relationships on Node
#  Later on we'll consider adding support for other Node attributes like inherited_from etc ...
#  And we'll look into adding support for Generic as well
class BaseNodeExtensionSchema(HashableModel):
    kind: str
    attributes: list[AttributeSchema] = Field(default_factory=list)
    relationships: list[RelationshipSchema] = Field(default_factory=list)


class NodeExtensionSchema(BaseNodeExtensionSchema):
    pass


class SchemaExtension(HashableModel):
    nodes: list[NodeExtensionSchema] = Field(default_factory=list)


NUMBER_POOL_SHORTHAND_DEPRECATION = (
    "Use of 'start_range' and 'end_range' on NumberPool attributes is deprecated, use 'ranges' instead"
)


class SchemaWarningType(Enum):
    DEPRECATION = "deprecation"
    IGNORED_VALUE = "ignored_value"
    KEPT_VALUE = "kept_value"
    RENAMED = "renamed"
    MIGRATE_NOT_FOUND = "migrate_not_found"


class SchemaWarningKind(BaseModel):
    kind: str = Field(..., description="The kind impacted by the warning")
    field: str | None = Field(default=None, description="The attribute or relationship impacted by the warning")


class SchemaWarning(BaseModel):
    type: SchemaWarningType = Field(..., description="The type of warning")
    kinds: list[SchemaWarningKind] = Field(default_factory=list, description="The kinds impacted by the warning")
    message: str = Field(..., description="The message that describes the warning")


class SchemaRoot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str | None = Field(default=None)
    generics: list[GenericSchema] = Field(default_factory=list)
    nodes: list[NodeSchema] = Field(default_factory=list)
    extensions: SchemaExtension = SchemaExtension()

    @classmethod
    def has_schema(cls, values: dict[str, Any], name: str) -> bool:
        """Check if a schema exist locally as a node or as a generic."""
        available_schemas = [item.kind for item in values.get("nodes", []) + values.get("generics", [])]
        if name not in available_schemas:
            return False

        return True

    def get(self, name: str) -> NodeSchema | GenericSchema:
        """Check if a schema exist locally as a node or as a generic.

        Raises:
            SchemaNotFoundError: When no node or generic with the given name exists locally.

        """
        for item in self.nodes + self.generics:
            if item.kind == name:
                return item

        raise SchemaNotFoundError(branch_name="undefined", identifier=name)

    def validate_reserved_names(self) -> list[str]:
        """Validate that no model, attribute or relationship uses a name reserved for internal use.

        Returns:
            One error message per restricted namespace and per reserved name suffix found, empty when the schema is valid.

        """
        return self._validate_namespaces() + self._validate_reserved_suffixes()

    def _validate_namespaces(self) -> list[str]:
        models = self.nodes + self.generics
        errors: list[str] = [
            f"Restricted namespace '{model.namespace}' used on '{model.name}'"
            for model in models
            if model.namespace in RESTRICTED_NAMESPACES
        ]

        for extension in self.extensions.nodes:
            try:
                namespace = parse_node_kind(extension.kind).namespace
            except ValueError:
                # A kind that does not parse matches no existing node, so merging the extension rejects it.
                continue
            if namespace in RESTRICTED_NAMESPACES:
                errors.append(f"Restricted namespace '{namespace}' used on extension of '{extension.kind}'")

        return errors

    def _validate_reserved_suffixes(self) -> list[str]:
        models = self.nodes + self.generics + self.extensions.nodes
        errors: list[str] = []
        for model in models:
            errors.extend(
                f"Reserved suffix '{RESOURCE_POOL_REL_SUFFIX}' used on attribute '{attr.name}' in '{model.kind}'"
                for attr in model.attributes
                if attr.name.endswith(RESOURCE_POOL_REL_SUFFIX)
            )
            errors.extend(
                f"Reserved suffix '{RESOURCE_POOL_REL_SUFFIX}' used on relationship '{rel.name}' in '{model.kind}'"
                for rel in model.relationships
                if rel.name.endswith(RESOURCE_POOL_REL_SUFFIX)
            )
        return errors

    def gather_warnings(self) -> list[SchemaWarning]:
        models = self.nodes + self.generics
        warnings: list[SchemaWarning] = []
        for model in models:
            if model.display_labels is not None:
                warnings.append(
                    SchemaWarning(
                        type=SchemaWarningType.DEPRECATION,
                        kinds=[SchemaWarningKind(kind=model.kind)],
                        message="display_labels are deprecated, use display_label instead",
                    )
                )
            if model.default_filter is not None:
                warnings.append(
                    SchemaWarning(
                        type=SchemaWarningType.DEPRECATION,
                        kinds=[SchemaWarningKind(kind=model.kind)],
                        message="default_filter is deprecated",
                    )
                )
            for attribute in model.attributes:
                if attribute.max_length is not None:
                    warnings.append(
                        SchemaWarning(
                            type=SchemaWarningType.DEPRECATION,
                            kinds=[SchemaWarningKind(kind=model.kind, field=attribute.name)],
                            message="Use of 'max_length' on attributes is deprecated, use parameters instead",
                        )
                    )
                if attribute.min_length is not None:
                    warnings.append(
                        SchemaWarning(
                            type=SchemaWarningType.DEPRECATION,
                            kinds=[SchemaWarningKind(kind=model.kind, field=attribute.name)],
                            message="Use of 'min_length' on attributes is deprecated, use parameters instead",
                        )
                    )

        warnings.extend(self._number_pool_shorthand_warnings())
        return warnings

    def _number_pool_shorthand_warnings(self) -> list[SchemaWarning]:
        models = self.nodes + self.generics + self.extensions.nodes
        return [
            SchemaWarning(
                type=SchemaWarningType.DEPRECATION,
                kinds=[SchemaWarningKind(kind=model.kind, field=attribute.name)],
                message=NUMBER_POOL_SHORTHAND_DEPRECATION,
            )
            for model in models
            for attribute in model.attributes
            if isinstance(attribute.parameters, NumberPoolParameters) and attribute.parameters.has_shorthand
        ]

    def generate_uuid(self) -> None:
        """Generate UUID for all nodes, attributes & relationships.

        Mainly useful during unit tests.

        """
        for node in self.nodes + self.generics:
            if not node.id:
                node.id = str(uuid.uuid4())
            for item in node.relationships + node.attributes:
                if not item.id:
                    item.id = str(uuid.uuid4())

    def merge(self, schema: SchemaRoot) -> SchemaRoot:
        """Return a new `SchemaRoot` after merging `self` with `schema`; a field that neither of them states stays unset."""
        return SchemaRoot.model_validate(
            deep_merge_dict(dicta=self.model_dump(exclude_unset=True), dictb=schema.model_dump(exclude_unset=True))
        )

    def duplicate(self) -> SchemaRoot:
        """Return a duplicate of the current schema, which states the same fields."""
        return SchemaRoot.model_validate(self.model_dump(exclude_unset=True))


internal_schema = internal.to_dict()

__all__ = [
    "AttributePathParsingError",
    "AttributeSchema",
    "BaseNodeSchema",
    "ContainerSchema",
    "DropdownChoice",
    "GenericSchema",
    "MainSchemaTypes",
    "NodeSchema",
    "ProfileSchema",
    "RelationshipSchema",
    "SchemaAttributePath",
    "SchemaAttributePathValue",
    "SchemaRoot",
    "TemplateSchema",
    "core_models",
    "internal_schema",
]
