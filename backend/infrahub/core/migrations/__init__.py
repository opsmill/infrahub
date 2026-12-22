from infrahub.core.constants import (
    SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD,
    SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE,
    SCHEMA_UPDATE_NODE_INHERIT_FROM_UPDATE,
    SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE,
    SCHEMA_UPDATE_NODE_REMOVE,
)
from infrahub.core.validators.enum import ConstraintIdentifier

from .schema.attribute_kind_update import AttributeKindUpdateMigration
from .schema.attribute_name_update import AttributeNameUpdateMigration
from .schema.attribute_supports_generated_schema import AttributeSupportsGeneratedSchemaMigration
from .schema.node_attribute_add import NodeAttributeAddMigration
from .schema.node_attribute_remove import NodeAttributeRemoveMigration
from .schema.node_kind_update import NodeKindUpdateMigration
from .schema.node_relationship_remove import NodeRelationshipRemoveMigration
from .schema.node_remove import NodeRemoveMigration
from .schema.node_uniqueness_constraints_update import NodeUniquenessConstraintsUpdateMigration
from .shared import SchemaMigration

MIGRATION_MAP: dict[str, type[SchemaMigration] | None] = {
    SCHEMA_UPDATE_NODE_REMOVE: NodeRemoveMigration,
    "node.branch.update": None,
    SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD: NodeAttributeAddMigration,
    SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE: NodeAttributeRemoveMigration,
    SCHEMA_UPDATE_NODE_INHERIT_FROM_UPDATE: NodeKindUpdateMigration,
    "node.name.update": NodeKindUpdateMigration,
    "node.namespace.update": NodeKindUpdateMigration,
    SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE: NodeRelationshipRemoveMigration,
    ConstraintIdentifier.NODE_UNIQUENESS_CONSTRAINTS_UPDATE.value: NodeUniquenessConstraintsUpdateMigration,
    "attribute.name.update": AttributeNameUpdateMigration,
    "attribute.branch.update": None,
    "attribute.kind.update": AttributeKindUpdateMigration,
    "attribute.optional.update": AttributeSupportsGeneratedSchemaMigration,
    "attribute.read_only.update": AttributeSupportsGeneratedSchemaMigration,
    "attribute.unique.update": AttributeSupportsGeneratedSchemaMigration,
    "relationship.branch.update": None,
    "relationship.direction.update": None,
    "relationship.identifier.update": None,
    "relationship.hierarchical.update": None,
}
