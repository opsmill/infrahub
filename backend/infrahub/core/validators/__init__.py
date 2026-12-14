from infrahub.core.constants import (
    SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD,
    SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE,
    SCHEMA_UPDATE_NODE_INHERIT_FROM_UPDATE,
    SCHEMA_UPDATE_NODE_RELATIONSHIP_ADD,
    SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE,
)
from infrahub.core.validators.attribute.min_max import AttributeNumberChecker

from .attribute.choices import AttributeChoicesChecker
from .attribute.enum import AttributeEnumChecker
from .attribute.kind import AttributeKindChecker
from .attribute.length import AttributeLengthChecker
from .attribute.number_pool import AttributeNumberPoolChecker
from .attribute.optional import AttributeOptionalChecker
from .attribute.regex import AttributeRegexChecker
from .attribute.unique import AttributeUniquenessChecker
from .enum import ConstraintIdentifier
from .interface import ConstraintCheckerInterface
from .node.attribute import NodeAttributeAddChecker
from .node.generate_profile import NodeGenerateProfileChecker
from .node.hierarchy import NodeHierarchyChecker
from .node.inherit_from import NodeInheritFromChecker
from .node.relationship import NodeRelationshipAddChecker
from .pool.rename import NumberPoolRenameChecker
from .pool.scope import NumberPoolScopeChecker
from .relationship.count import RelationshipCountChecker
from .relationship.optional import RelationshipOptionalChecker
from .relationship.peer import RelationshipPeerChecker, RelationshipPeerParentChecker
from .uniqueness.checker import UniquenessChecker

CONSTRAINT_VALIDATOR_MAP: dict[str, type[ConstraintCheckerInterface] | None] = {
    "attribute.kind.update": AttributeKindChecker,
    "attribute.regex.update": AttributeRegexChecker,
    ConstraintIdentifier.ATTRIBUTE_PARAMETERS_REGEX_UPDATE.value: AttributeRegexChecker,
    "attribute.enum.update": AttributeEnumChecker,
    "attribute.min_length.update": AttributeLengthChecker,
    "attribute.max_length.update": AttributeLengthChecker,
    ConstraintIdentifier.ATTRIBUTE_PARAMETERS_MIN_LENGTH_UPDATE.value: AttributeLengthChecker,
    ConstraintIdentifier.ATTRIBUTE_PARAMETERS_MAX_LENGTH_UPDATE.value: AttributeLengthChecker,
    ConstraintIdentifier.ATTRIBUTE_PARAMETERS_MIN_VALUE_UPDATE.value: AttributeNumberChecker,
    ConstraintIdentifier.ATTRIBUTE_PARAMETERS_MAX_VALUE_UPDATE.value: AttributeNumberChecker,
    ConstraintIdentifier.ATTRIBUTE_PARAMETERS_EXCLUDED_VALUES_UPDATE.value: AttributeNumberChecker,
    ConstraintIdentifier.ATTRIBUTE_PARAMETERS_START_RANGE_UPDATE: AttributeNumberPoolChecker,
    ConstraintIdentifier.ATTRIBUTE_PARAMETERS_END_RANGE_UPDATE: AttributeNumberPoolChecker,
    ConstraintIdentifier.ATTRIBUTE_PARAMETERS_RANGES_UPDATE.value: AttributeNumberPoolChecker,
    "attribute.unique.update": AttributeUniquenessChecker,
    "attribute.optional.update": AttributeOptionalChecker,
    "attribute.choices.update": AttributeChoicesChecker,
    "relationship.peer.update": RelationshipPeerChecker,
    "relationship.cardinality.update": RelationshipCountChecker,
    "relationship.optional.update": RelationshipOptionalChecker,
    "relationship.min_count.update": RelationshipCountChecker,
    "relationship.max_count.update": RelationshipCountChecker,
    "relationship.common_parent.update": RelationshipPeerParentChecker,
    SCHEMA_UPDATE_NODE_INHERIT_FROM_UPDATE: NodeInheritFromChecker,
    "node.name.update": NumberPoolRenameChecker,
    "node.namespace.update": NumberPoolRenameChecker,
    ConstraintIdentifier.NODE_UNIQUENESS_CONSTRAINTS_UPDATE.value: UniquenessChecker,
    ConstraintIdentifier.NODE_PARENT_UPDATE.value: NodeHierarchyChecker,
    ConstraintIdentifier.NODE_CHILDREN_UPDATE.value: NodeHierarchyChecker,
    ConstraintIdentifier.NODE_HIERARCHY_UPDATE.value: NodeHierarchyChecker,
    ConstraintIdentifier.NODE_HIERARCHICAL_UPDATE.value: NodeHierarchyChecker,
    "node.generate_profile.update": NodeGenerateProfileChecker,
    SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD: NodeAttributeAddChecker,
    SCHEMA_UPDATE_NODE_RELATIONSHIP_ADD: NodeRelationshipAddChecker,
    SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE: NumberPoolScopeChecker,
    SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE: NumberPoolScopeChecker,
    "attribute.name.update": NumberPoolScopeChecker,
    "relationship.name.update": NumberPoolScopeChecker,
    ConstraintIdentifier.ATTRIBUTE_PARAMETERS_ALLOCATION_SCOPE_UPDATE.value: NumberPoolScopeChecker,
}
