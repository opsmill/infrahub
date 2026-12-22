from __future__ import annotations

from enum import Flag, StrEnum, auto

from infrahub.core.constants import infrahubkind as InfrahubKind  # noqa: N812
from infrahub.exceptions import ValidationError
from infrahub.utils import InfrahubNumberEnum, InfrahubStringEnum

from .schema import (
    DISPLAY_LABEL_ATTRIBUTE_NAME,
    HFID_ATTRIBUTE_NAME,
    FlagProperty,
    HierarchySide,
    NodeProperty,
    SchemaElementPathType,
    UpdateSupport,
    UpdateValidationErrorType,
    Visibility,
)

__all__ = [
    "DISPLAY_LABEL_ATTRIBUTE_NAME",
    "HFID_ATTRIBUTE_NAME",
    "FlagProperty",
    "HierarchySide",
    "InfrahubKind",
    "NodeProperty",
    "SchemaElementPathType",
    "UpdateSupport",
    "UpdateValidationErrorType",
    "ValidationError",
    "Visibility",
]


GLOBAL_BRANCH_NAME = "-global-"

DEFAULT_IP_NAMESPACE = "default"

RESERVED_BRANCH_NAMES = [GLOBAL_BRANCH_NAME]

NODE_METADATA_PREFIX = "node_metadata"

LINK_PROPERTY_PREFIX = "_relation__"
"""The prefix of the name of a link property in the input and the output of a relationship peer."""

LINK_OWNER_KEY = f"{LINK_PROPERTY_PREFIX}{NodeProperty.OWNER.value}"
LINK_SOURCE_KEY = f"{LINK_PROPERTY_PREFIX}{NodeProperty.SOURCE.value}"

RESERVED_ATTR_REL_NAMES = [
    "any",
    "attribute",
    "attributes",
    "attr",
    "attrs",
    "relationship",
    "relationships",
    "rel",
    "rels",
    "save",
    "hfid",
    "process_pools",
    NODE_METADATA_PREFIX,
]

RESERVED_ATTR_REL_HIERARCHICAL_NAMES = [
    "ancestors",
    "descendants",
]

RESERVED_ATTR_GEN_NAMES = ["type"]

NULL_VALUE = "NULL"

EVENT_NAMESPACE = "infrahub"

SYSTEM_USER_ID = "__system__"


class EventType(InfrahubStringEnum):
    BRANCH_CREATED = f"{EVENT_NAMESPACE}.branch.created"
    BRANCH_DELETED = f"{EVENT_NAMESPACE}.branch.deleted"
    BRANCH_MERGED = f"{EVENT_NAMESPACE}.branch.merged"
    BRANCH_MIGRATED = f"{EVENT_NAMESPACE}.branch.migrated"
    BRANCH_REBASED = f"{EVENT_NAMESPACE}.branch.rebased"

    SCHEMA_UPDATED = f"{EVENT_NAMESPACE}.schema.updated"
    SCHEMA_CHANGE_STAGED = f"{EVENT_NAMESPACE}.schema_change.staged"
    SCHEMA_CHANGE_DISCARDED = f"{EVENT_NAMESPACE}.schema_change.discarded"
    SCHEMA_CHANGE_APPLIED = f"{EVENT_NAMESPACE}.schema_change.applied"

    NODE_CREATED = f"{EVENT_NAMESPACE}.node.created"
    NODE_UPDATED = f"{EVENT_NAMESPACE}.node.updated"
    NODE_DELETED = f"{EVENT_NAMESPACE}.node.deleted"

    GROUP_MEMBER_ADDED = f"{EVENT_NAMESPACE}.group.member_added"
    GROUP_MEMBER_REMOVED = f"{EVENT_NAMESPACE}.group.member_removed"
    GROUP_AUTO_CREATED = f"{EVENT_NAMESPACE}.group.auto_created"
    GROUP_AUTO_CREATE_REJECTED = f"{EVENT_NAMESPACE}.group.auto_create_rejected"
    GROUP_AUTO_CREATE_CAPPED = f"{EVENT_NAMESPACE}.group.auto_create_capped"

    PROPOSED_CHANGE_MERGED = f"{EVENT_NAMESPACE}.proposed_change.merged"
    PROPOSED_CHANGE_REVIEW_REQUESTED = f"{EVENT_NAMESPACE}.proposed_change.review_requested"
    PROPOSED_CHANGE_APPROVED = f"{EVENT_NAMESPACE}.proposed_change.approved"
    PROPOSED_CHANGE_REJECTED = f"{EVENT_NAMESPACE}.proposed_change.rejected"
    PROPOSED_CHANGE_APPROVAL_REVOKED = f"{EVENT_NAMESPACE}.proposed_change.approval_revoked"
    PROPOSED_CHANGE_APPROVALS_REVOKED = f"{EVENT_NAMESPACE}.proposed_change.approvals_revoked"
    PROPOSED_CHANGE_REJECTION_REVOKED = f"{EVENT_NAMESPACE}.proposed_change.rejection_revoked"
    PROPOSED_CHANGE_THREAD_CREATED = f"{EVENT_NAMESPACE}.proposed_change_thread.created"
    PROPOSED_CHANGE_THREAD_UPDATED = f"{EVENT_NAMESPACE}.proposed_change_thread.updated"

    REPOSITORY_UPDATE_COMMIT = f"{EVENT_NAMESPACE}.repository.update_commit"

    ARTIFACT_CREATED = f"{EVENT_NAMESPACE}.artifact.created"
    ARTIFACT_UPDATED = f"{EVENT_NAMESPACE}.artifact.updated"

    VALIDATOR_STARTED = f"{EVENT_NAMESPACE}.validator.started"
    VALIDATOR_PASSED = f"{EVENT_NAMESPACE}.validator.passed"
    VALIDATOR_FAILED = f"{EVENT_NAMESPACE}.validator.failed"

    ACCOUNT_LOGGED_IN = f"{EVENT_NAMESPACE}.account.logged_in"
    ACCOUNT_LOGGED_OUT = f"{EVENT_NAMESPACE}.account.logged_out"

    TRACE_SAMPLE_RATIO_UPDATED = f"{EVENT_NAMESPACE}.trace.sample_ratio_updated"


class PermissionLevel(Flag):
    READ = 1
    WRITE = 2
    ADMIN = 3
    DEFAULT = 0


class GlobalPermissions(InfrahubStringEnum):
    EDIT_DEFAULT_BRANCH = "edit_default_branch"
    SUPER_ADMIN = "super_admin"
    MERGE_BRANCH = "merge_branch"
    REBASE_BRANCH = "rebase_branch"
    DELETE_BRANCH = "delete_branch"
    MERGE_PROPOSED_CHANGE = "merge_proposed_change"
    REVIEW_PROPOSED_CHANGE = "review_proposed_change"
    MANAGE_SCHEMA = "manage_schema"
    MANAGE_ACCOUNTS = "manage_accounts"
    MANAGE_GLOBAL_PREFERENCES = "manage_global_preferences"
    MANAGE_OWNERSHIP = "manage_ownership"
    MANAGE_PERMISSIONS = "manage_permissions"
    MANAGE_REPOSITORIES = "manage_repositories"
    OVERRIDE_CONTEXT = "override_context"
    READ_TELEMETRY = "read_telemetry"
    UPDATE_OBJECT_HFID_DISPLAY_LABEL = "update_object_hfid_display_label"


class PermissionAction(InfrahubStringEnum):
    ANY = "any"
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    VIEW = "view"
    HAND_OVER = "hand_over"
    """Change the owners of a node. The `any` action does not include it."""


class PermissionAppliesTo(InfrahubStringEnum):
    """The nodes of its kind that an object permission applies to, by their owners."""

    ALL_OBJECTS = "all_objects"
    OWNED_OBJECTS = "owned_objects"
    OBJECTS_WITHOUT_OWNERS = "objects_without_owners"


class PermissionDecision(InfrahubNumberEnum):
    DENY = 1
    ALLOW_DEFAULT = 2
    ALLOW_OTHER = 4
    ALLOW_ALL = 6


class AccountType(InfrahubStringEnum):
    USER = "User"
    SCRIPT = "Script"
    BOT = "Bot"
    Git = "Git"


class NumberPoolType(InfrahubStringEnum):
    USER = "User"
    SCHEMA = "Schema"


class AccountStatus(InfrahubStringEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class ArtifactStatus(InfrahubStringEnum):
    ERROR = "Error"
    PENDING = "Pending"
    PROCESSING = "Processing"
    READY = "Ready"


class ArtifactEncryption(InfrahubStringEnum):
    PLAINTEXT = "plaintext"
    ENCRYPTED = "encrypted"
    UNREADABLE = "unreadable"


class BranchSupportType(InfrahubStringEnum):
    AWARE = "aware"
    AGNOSTIC = "agnostic"
    LOCAL = "local"


class ComputedAttributeKind(InfrahubStringEnum):
    USER = "User"
    JINJA2 = "Jinja2"
    TRANSFORM_PYTHON = "TransformPython"


class BranchConflictKeep(InfrahubStringEnum):
    TARGET = "target"
    SOURCE = "source"


class AllowOverrideType(InfrahubStringEnum):
    NONE = "none"
    ANY = "any"


class RepositoryObjects(InfrahubStringEnum):
    OBJECT = "object"
    MENU = "menu"


class ContentType(InfrahubStringEnum):
    APPLICATION_JSON = "application/json"
    APPLICATION_YAML = "application/yaml"
    APPLICATION_XML = "application/xml"
    APPLICATION_HCL = "application/hcl"
    TEXT_PLAIN = "text/plain"
    TEXT_MARKDOWN = "text/markdown"
    TEXT_CSV = "text/csv"
    IMAGE_SVG = "image/svg+xml"


class CheckType(InfrahubStringEnum):
    ARTIFACT = "artifact"
    DATA = "data"
    GENERATOR = "generator"
    REPOSITORY = "repository"
    SCHEMA = "schema"
    TEST = "test"
    USER = "user"
    ALL = "all"


class RepositoryInternalStatus(InfrahubStringEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    STAGING = "staging"


class RepositorySyncStatus(InfrahubStringEnum):
    UNKNOWN = "unknown"
    IN_SYNC = "in-sync"
    ERROR_IMPORT = "error-import"
    ERROR_REF_MISSING = "error-ref-missing"
    SYNCING = "syncing"


class RepositoryDeliveryStatus(InfrahubStringEnum):
    NONE = "none"
    PENDING = "pending"
    ACTION_REQUIRED = "action-required"


class RepositoryDeliveryFailureCause(InfrahubStringEnum):
    REMOTE_UNREACHABLE = "remote-unreachable"
    REMOTE_ADVANCED = "remote-advanced"
    RECORD_FAILED = "record-failed"
    NOT_FOUND = "not-found"
    CERTIFICATE = "certificate"
    CREDENTIALS = "credentials"
    PERMISSION = "permission"
    IMPORT_INTERRUPTED = "import-interrupted"
    IMPORT_FAILED = "import-failed"
    REPLAY_CONFLICT = "replay-conflict"
    SOURCE_DISCARDED = "source-discarded"
    DESTINATION_REWRITTEN = "destination-rewritten"
    UNCLASSIFIED = "unclassified"


class FullRegenerationReason(StrEnum):
    """Why a regeneration covers every definition instead of a selection.

    The delivery state of a repository stores the member names, so a member must not be renamed.
    """

    FEATURE_DISABLED = "Selective post-merge execution disabled"
    NO_SUMMARY_CAPTURED = "No merge diff summary captured"
    SUMMARY_UNAVAILABLE = "Merge diff summary unavailable"
    SELECTION_FAILED = "Selective post-merge regeneration failed"
    UNHELD_FOLLOW_UP = "Merge follow-ups ran without a hold"
    TERMINAL_SELECTION_FAILED = "Terminals could not be targeted from the cascade output"
    HELD_SET_UNRESOLVED = "Held regeneration could not be resolved"


class RepositoryOperationalStatus(InfrahubStringEnum):
    UNKNOWN = "unknown"
    ERROR_CRED = "error-cred"
    ERROR_CONNECTION = "error-connection"
    ERROR = "error"
    ONLINE = "online"


class RepositoryGitCondition(InfrahubStringEnum):
    IN_SYNC = "in_sync"
    BEHIND = "behind"
    REWRITTEN = "rewritten"
    ORPHANED = "orphaned"
    REF_MISSING = "ref_missing"
    NO_REMOTE = "no_remote"
    NOT_TRACKED = "not_tracked"
    UNAVAILABLE = "unavailable"


class RepositoryCommitState(InfrahubStringEnum):
    HEAD = "head"
    IMPORTED = "imported"
    PENDING = "pending"
    HISTORY = "history"
    UNRELATED = "unrelated"
    NOT_ON_BRANCH = "not_on_branch"


class RepositoryGitUnavailableReason(InfrahubStringEnum):
    NOT_CLONED = "not_cloned"
    NOT_IMPLEMENTED = "not_implemented"


class DiffAction(InfrahubStringEnum):
    ADDED = "added"
    REMOVED = "removed"
    UPDATED = "updated"
    UNCHANGED = "unchanged"


class GeneratorInstanceStatus(InfrahubStringEnum):
    ERROR = "Error"
    PENDING = "Pending"
    PROCESSING = "Processing"
    READY = "Ready"


class MutationAction(InfrahubStringEnum):
    CREATED = "created"
    DELETED = "deleted"
    UPDATED = "updated"
    UNDEFINED = "undefined"

    @classmethod
    def from_diff_action(cls, diff_action: DiffAction) -> MutationAction:
        match diff_action:
            case DiffAction.ADDED:
                return MutationAction.CREATED
            case DiffAction.REMOVED:
                return MutationAction.DELETED
            case DiffAction.UPDATED:
                return MutationAction.UPDATED
            case DiffAction.UNCHANGED:
                return MutationAction.UNDEFINED


class PathResourceType(InfrahubStringEnum):
    SCHEMA = "schema"
    DATA = "data"
    FILE = "file"


class SchemaPathType(InfrahubStringEnum):
    NODE = "node"
    ATTRIBUTE = "attribute"
    RELATIONSHIP = "relationship"


class SchemaOperationCause(InfrahubStringEnum):
    """Whether an operation sets the value that a schema update acts on, or only a value that the schema derives it from."""

    STATED = "stated"
    DERIVED = "derived"


# The schema updates whose name is not built from the property of their schema path.
SCHEMA_UPDATE_NODE_REMOVE = "node.remove"
SCHEMA_UPDATE_NODE_INHERIT_FROM_UPDATE = "node.inherit_from.update"
SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD = "node.attribute.add"
SCHEMA_UPDATE_NODE_RELATIONSHIP_ADD = "node.relationship.add"
SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE = "node.attribute.remove"
SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE = "node.relationship.remove"


class PathType(InfrahubStringEnum):
    NODE = "node"
    ATTRIBUTE = "attribute"
    RELATIONSHIP_ONE = "relationship_one"
    RELATIONSHIP_MANY = "relationship_many"

    @classmethod
    def from_relationship(cls, relationship: RelationshipCardinality) -> PathType:
        if relationship == RelationshipCardinality.ONE:
            return cls("relationship_one")

        return cls("relationship_many")


class HashableModelState(InfrahubStringEnum):
    PRESENT = "present"
    ABSENT = "absent"


class SchemaAttributeDisplay(InfrahubStringEnum):
    DEFAULT = "default"
    EXTRA = "extra"


class RelationshipCardinality(InfrahubStringEnum):
    ONE = "one"
    MANY = "many"


class RelationshipKind(InfrahubStringEnum):
    GENERIC = "Generic"
    ATTRIBUTE = "Attribute"
    COMPONENT = "Component"
    PARENT = "Parent"
    GROUP = "Group"
    HIERARCHY = "Hierarchy"
    PROFILE = "Profile"
    TEMPLATE = "Template"


TEMPLATE_COPIED_RELATIONSHIP_KINDS = frozenset(
    {RelationshipKind.ATTRIBUTE, RelationshipKind.GENERIC, RelationshipKind.PROFILE}
)
"""The kinds of the relationships whose peers an object template copies to its nodes."""


class RelationshipStatus(InfrahubStringEnum):
    ACTIVE = "active"
    DELETED = "deleted"


class RelationshipDirection(InfrahubStringEnum):
    BIDIR = "bidirectional"
    OUTBOUND = "outbound"
    INBOUND = "inbound"

    @property
    def neighbor_direction(self) -> RelationshipDirection:
        NEIGHBOR_MAP = {
            RelationshipDirection.BIDIR: RelationshipDirection.BIDIR,
            RelationshipDirection.INBOUND: RelationshipDirection.OUTBOUND,
            RelationshipDirection.OUTBOUND: RelationshipDirection.INBOUND,
        }
        return NEIGHBOR_MAP[self]


class RelationshipHierarchyDirection(InfrahubStringEnum):
    ANCESTORS = "ancestors"
    DESCENDANTS = "descendants"


class RelationshipDeleteBehavior(InfrahubStringEnum):
    NO_ACTION = "no-action"
    CASCADE = "cascade"


class Severity(InfrahubStringEnum):
    SUCCESS = "success"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class TaskConclusion(InfrahubStringEnum):
    UNKNOWN = "unknown"
    FAILURE = "failure"
    SUCCESS = "success"


class ValidatorConclusion(InfrahubStringEnum):
    UNKNOWN = "unknown"
    FAILURE = "failure"
    SUCCESS = "success"


class ValidatorState(InfrahubStringEnum):
    QUEUED = "queued"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


class PoolRecordProvenance(InfrahubStringEnum):
    """Whether the pool allocated a value or a user provided it."""

    ALLOCATED = "allocated"
    PROVIDED = "provided"


class AttributeDBNodeType(Flag):
    DEFAULT = auto()
    INDEX_ONLY = auto()
    IPHOST_ONLY = auto()
    IPNETWORK_ONLY = auto()
    INDEXED = DEFAULT | INDEX_ONLY
    IPHOST = DEFAULT | INDEX_ONLY | IPHOST_ONLY
    IPNETWORK = DEFAULT | INDEX_ONLY | IPNETWORK_ONLY


NUMBER_POOL_ATTRIBUTE_KIND = "NumberPool"

# The attribute kinds a number pool can track, which report the pool as their GraphQL `source`
POOL_TRACKED_ATTRIBUTE_KINDS = frozenset({"Number", NUMBER_POOL_ATTRIBUTE_KIND})


class MetadataOptions(Flag):
    NONE = 0
    SOURCE = auto()
    OWNER = auto()
    LINKED_NODES = SOURCE | OWNER
    IS_PROTECTED = auto()
    CREATED_BY = auto()
    CREATED_AT = auto()
    UPDATED_BY = auto()
    UPDATED_AT = auto()
    TIMESTAMPS = CREATED_AT | UPDATED_AT
    USERS = CREATED_BY | UPDATED_BY
    USER_TIMESTAMPS = TIMESTAMPS | USERS
    TRACKING_POOL = auto()


INTERNAL_NAMESPACE = "Internal"
PROFILE_NAMESPACE = "Profile"
TEMPLATE_NAMESPACE = "Template"

RESTRICTED_NAMESPACES: list[str] = [
    "Account",
    "Branch",
    "Builtin",
    "Core",
    "Deprecated",
    "Diff",
    "Infrahub",
    "Internal",
    "Lineage",
    "Schema",
    PROFILE_NAMESPACE,
    TEMPLATE_NAMESPACE,
]

NODE_NAME_REGEX = r"^[A-Z][a-zA-Z0-9]+$"
DEFAULT_NAME_MIN_LENGTH = 2
NAME_REGEX = r"^[a-z0-9\_]+$"
NAME_REGEX_OR_EMPTY = r"^[a-z0-9\_]*$"
DEFAULT_DESCRIPTION_LENGTH = 128

DEFAULT_NAME_MAX_LENGTH = 32
DEFAULT_LABEL_MAX_LENGTH = 64
DEFAULT_KIND_MIN_LENGTH = 3
DEFAULT_KIND_MAX_LENGTH = 64
NAMESPACE_REGEX = r"^[A-Z][a-z0-9]+$"
NODE_KIND_REGEX = r"^[A-Z][a-zA-Z0-9]+$"
DEFAULT_REL_IDENTIFIER_LENGTH = 128

OBJECT_TEMPLATE_RELATIONSHIP_NAME = "object_template"
OBJECT_TEMPLATE_NAME_ATTR = "template_name"
# Kinds that cannot be auto-generated as subtemplates. When used as COMPONENT/PARENT peers,
# the template relationship points to the original node instead of a template version.
SUBTEMPLATE_EXCLUDED_KINDS = [
    InfrahubKind.NUMBERPOOL,
    InfrahubKind.IPADDRESSPOOL,
    InfrahubKind.IPPREFIXPOOL,
    InfrahubKind.RESOURCEPOOL,
]
PROFILE_NODE_RELATIONSHIP_IDENTIFIER = "node__profile"
PROFILE_TEMPLATE_RELATIONSHIP_IDENTIFIER = "template__profile"
PROFILES_RELATIONSHIP_NAME = "profiles"
