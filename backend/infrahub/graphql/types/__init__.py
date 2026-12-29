from __future__ import annotations

from infrahub.core.constants import LINK_PROPERTY_PREFIX

from .attribute import (
    AnyAttributeType,
    AttributeInterface,
    BaseAttribute,
    BoolAttributeType,
    CheckboxAttributeType,
    DropdownFields,
    DropdownType,
    IntAttributeType,
    IPAddressType,
    IPHostType,
    IPNetworkType,
    JSONAttributeType,
    ListAttributeType,
    MacAddressType,
    NumberAttributeType,
    NumberPoolRangeInput,
    RelatedIPAddressNodeInput,
    RelatedIPPrefixNodeInput,
    RelatedNodeInput,
    StrAttributeType,
    TextAttributeType,
)
from .branch import BranchType, InfrahubBranch, InfrahubBranchType
from .interface import InfrahubInterface
from .node import InfrahubObject
from .permission import PaginatedObjectPermission
from .relationship import RelationshipNode
from .repository_branch_status import (
    InfrahubRepositoryBranchStatusEdge,
    InfrahubRepositoryBranchStatusNode,
    InfrahubRepositoryBranchStatusType,
)
from .standard_node import InfrahubObjectType
from .task import TaskNodes
from .task_log import TaskLog, TaskLogEdge, TaskLogNodes
from .upload import Upload

__all__ = [
    "AnyAttributeType",
    "AttributeInterface",
    "BaseAttribute",
    "BoolAttributeType",
    "BranchType",
    "CheckboxAttributeType",
    "DropdownFields",
    "DropdownType",
    "IPAddressType",
    "IPHostType",
    "IPNetworkType",
    "InfrahubBranch",
    "InfrahubBranchType",
    "InfrahubInterface",
    "InfrahubObject",
    "InfrahubObjectType",
    "InfrahubRepositoryBranchStatusEdge",
    "InfrahubRepositoryBranchStatusNode",
    "InfrahubRepositoryBranchStatusType",
    "IntAttributeType",
    "JSONAttributeType",
    "ListAttributeType",
    "MacAddressType",
    "NumberAttributeType",
    "NumberPoolRangeInput",
    "PaginatedObjectPermission",
    "RelatedIPAddressNodeInput",
    "RelatedIPPrefixNodeInput",
    "RelatedNodeInput",
    "RelationshipNode",
    "StrAttributeType",
    "TaskLog",
    "TaskLogEdge",
    "TaskLogNodes",
    "TaskNodes",
    "TextAttributeType",
    "Upload",
]


RELATIONS_PROPERTY_MAP: dict[str, str] = {
    **{name: f"{LINK_PROPERTY_PREFIX}{name}" for name in ("is_protected", "owner", "source", "updated_at")},
    "__typename": "__typename",
}

RELATIONS_PROPERTY_MAP_REVERSED = {value: key for key, value in RELATIONS_PROPERTY_MAP.items()}
