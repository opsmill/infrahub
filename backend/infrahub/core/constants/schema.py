from enum import Enum, Flag, IntEnum, auto

from infrahub.utils import InfrahubStringEnum

PARENT_CHILD_IDENTIFIER = "parent__child"
RESOURCE_POOL_REL_SUFFIX = "_from_resource_pool"
SCHEMA_ATTRIBUTE_PATH_MAX_SEGMENTS = 2
SCHEMA_RELATIONSHIP_PATH_MAX_SEGMENTS = SCHEMA_ATTRIBUTE_PATH_MAX_SEGMENTS + 1

HFID_ATTRIBUTE_NAME = "human_friendly_id"
DISPLAY_LABEL_ATTRIBUTE_NAME = "display_label"

SCHEMA_KIND_NAMESPACE_PROPERTY = "namespace"
SCHEMA_KIND_NAME_PROPERTIES = ("name", SCHEMA_KIND_NAMESPACE_PROPERTY)
"""The properties of a kind that form its kind name, in the order their operations come."""

SCHEMA_ELEMENT_NAME_PROPERTY = "name"

INHERIT_FROM_PROPERTY = "inherit_from"
UNIQUENESS_CONSTRAINTS_PROPERTY = "uniqueness_constraints"
HUMAN_FRIENDLY_ID_PROPERTY = "human_friendly_id"
DISPLAY_LABELS_PROPERTY = "display_labels"
ORDER_BY_PROPERTY = "order_by"
DEFAULT_FILTER_PROPERTY = "default_filter"
HIERARCHY_PROPERTY = "hierarchy"
HIERARCHICAL_PROPERTY = "hierarchical"
PARENT_PROPERTY = "parent"
CHILDREN_PROPERTY = "children"
GENERATE_TEMPLATE_PROPERTY = "generate_template"
UNIQUE_PROPERTY = "unique"
OPTIONAL_PROPERTY = "optional"
DEFAULT_VALUE_PROPERTY = "default_value"
DEPRECATION_PROPERTY = "deprecation"
CARDINALITY_PROPERTY = "cardinality"
MIN_COUNT_PROPERTY = "min_count"
MAX_COUNT_PROPERTY = "max_count"
PEER_PROPERTY = "peer"
CHOICES_PROPERTY = "choices"
USED_BY_PROPERTY = "used_by"
RELATIONSHIP_HIERARCHICAL_PROPERTY = "hierarchical"

SCHEMA_KIND_PROPERTIES_NAMING_KINDS = (
    INHERIT_FROM_PROPERTY,
    HIERARCHY_PROPERTY,
    PARENT_PROPERTY,
    CHILDREN_PROPERTY,
    USED_BY_PROPERTY,
)
"""The properties of a node or a generic whose value names one kind, or lists kinds."""

SCHEMA_RELATIONSHIP_PROPERTIES_NAMING_KINDS = (PEER_PROPERTY, RELATIONSHIP_HIERARCHICAL_PROPERTY)
"""The properties of a relationship whose value names a kind; no property of an attribute names one."""


class HierarchySide(InfrahubStringEnum):
    PARENT = "parent"
    CHILDREN = "children"


class FlagProperty(Enum):
    IS_PROTECTED = "is_protected"


class NodeProperty(Enum):
    SOURCE = "source"
    OWNER = "owner"


class UpdateSupport(Enum):
    NOT_SUPPORTED = "not_supported"
    ALLOWED = "allowed"
    MIGRATION_REQUIRED = "migration_required"
    VALIDATE_CONSTRAINT = "validate_constraint"
    NOT_APPLICABLE = "not_applicable"


class Visibility(IntEnum):
    """Ordinal classification of who may see or set a schema field.

    The ordering is meaningful: a field is included in a given model variant when the
    variant's minimum level is at or below the field's visibility (write ⊆ read ⊆ internal).
    """

    INTERNAL = 0
    READ = 1
    WRITE = 2


class UpdateValidationErrorType(Enum):
    NOT_SUPPORTED = "not_supported"
    VALIDATOR_FAILED = "validator_failed"
    MIGRATION_NOT_AVAILABLE = "migration_not_available"
    VALIDATOR_NOT_AVAILABLE = "validator_not_available"


class SchemaElementPathType(Flag):
    ATTR_WITH_PROP = auto()
    ATTR_NO_PROP = auto()
    ATTR = ATTR_WITH_PROP | ATTR_NO_PROP

    REL_MANY_NO_ATTR = auto()
    REL_MANY_ATTR = auto()
    REL_MANY = REL_MANY_NO_ATTR | REL_MANY_ATTR

    REL_ONE_MANDATORY_NO_ATTR = auto()
    REL_ONE_MANDATORY_ATTR_WITH_PROP = auto()
    REL_ONE_MANDATORY_ATTR_NO_PROP = auto()
    REL_ONE_MANDATORY_ATTR = REL_ONE_MANDATORY_ATTR_WITH_PROP | REL_ONE_MANDATORY_ATTR_NO_PROP
    REL_ONE_MANDATORY = REL_ONE_MANDATORY_ATTR | REL_ONE_MANDATORY_NO_ATTR
    REL_ONE_OPTIONAL_ATTR_WITH_PROP = auto()
    REL_ONE_OPTIONAL_ATTR_NO_PROP = auto()
    REL_ONE_OPTIONAL_ATTR = REL_ONE_OPTIONAL_ATTR_WITH_PROP | REL_ONE_OPTIONAL_ATTR_NO_PROP
    REL_ONE_OPTIONAL_NO_ATTR = auto()
    REL_ONE_OPTIONAL = REL_ONE_OPTIONAL_ATTR | REL_ONE_OPTIONAL_NO_ATTR
    REL_ONE = REL_ONE_MANDATORY | REL_ONE_OPTIONAL
    REL_ONE_ATTR_WITH_PROP = REL_ONE_MANDATORY_ATTR_WITH_PROP | REL_ONE_OPTIONAL_ATTR_WITH_PROP
    REL_ONE_ATTR = REL_ONE_MANDATORY_ATTR | REL_ONE_OPTIONAL_ATTR
    REL_ONE_NO_ATTR = REL_ONE_MANDATORY_NO_ATTR | REL_ONE_OPTIONAL_NO_ATTR

    REL = REL_ONE | REL_MANY
    REL_ATTR = REL_ONE_MANDATORY_ATTR | REL_ONE_OPTIONAL_ATTR | REL_MANY_ATTR
    RELS_NO_ATTR = REL_ONE_MANDATORY_NO_ATTR | REL_ONE_OPTIONAL_NO_ATTR | REL_MANY_NO_ATTR
