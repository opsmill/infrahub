from infrahub.core.constants import (
    AllowOverrideType,
    BranchSupportType,
    GlobalPermissions,
    InfrahubKind,
    PermissionAction,
    PermissionAppliesTo,
    PermissionDecision,
    SchemaAttributeDisplay,
)
from infrahub.core.constants import RelationshipCardinality as Cardinality
from infrahub.core.constants import RelationshipKind as RelKind

from ...attribute_schema import AttributeSchema as Attr
from ...dropdown import DropdownChoice
from ...generic_schema import GenericSchema
from ...node_schema import NodeSchema
from ...relationship_schema import (
    RelationshipSchema as Rel,
)

core_base_permission = GenericSchema(
    name="BasePermission",
    namespace="Core",
    description="A permission grants right to an account",
    label="Base permission",
    icon="mdi:user-key",
    include_in_menu=False,
    generate_profile=False,
    restricted_namespaces=["Core"],
    documentation="/deploy-manage/user-management/permissions-roles/overview/",
    attributes=[
        Attr(name="description", kind="Text", optional=True),
        Attr(
            name="identifier",
            kind="Text",
            description="Identifier for the permission",
            read_only=True,
            optional=True,
            allow_override=AllowOverrideType.NONE,
        ),
    ],
    relationships=[
        Rel(
            name="roles",
            peer=InfrahubKind.ACCOUNTROLE,
            optional=True,
            identifier="role__permissions",
            cardinality=Cardinality.MANY,
            kind=RelKind.ATTRIBUTE,
        )
    ],
)

core_object_permission = NodeSchema(
    name="ObjectPermission",
    namespace="Core",
    description="A permission that grants rights to perform actions on objects",
    label="Object permission",
    include_in_menu=False,
    order_by=["namespace__value", "name__value", "action__value", "decision__value"],
    display_label=(
        "object:{{ namespace__value }}:{{ name__value }}:{{ action__value | value_to_permission_action_name | lower }}:"
        "{{ decision__value | value_to_permission_decision_name | lower }}"
        "{{ applies_to__value | permission_applies_to_suffix }}"
    ),
    human_friendly_id=["namespace__value", "name__value", "action__value", "decision__value", "applies_to__value"],
    uniqueness_constraints=[
        ["namespace__value", "name__value", "action__value", "decision__value", "applies_to__value"]
    ],
    generate_profile=False,
    inherit_from=[InfrahubKind.BASEPERMISSION],
    documentation="/deploy-manage/user-management/permissions-roles/overview/",
    attributes=[
        Attr(
            name="namespace",
            kind="Text",
            description="Namespace of the object type this permission applies to",
            order_weight=2000,
        ),
        Attr(name="name", kind="Text", order_weight=3000),
        Attr(
            name="action",
            kind="Text",
            description="The action this permission grants or denies",
            enum=PermissionAction.available_types(),
            default_value=PermissionAction.ANY.value,
            order_weight=4000,
        ),
        Attr(
            name="decision",
            kind="Number",
            enum=PermissionDecision.available_types(),
            default_value=PermissionDecision.ALLOW_ALL.value,
            order_weight=5000,
            description="Decide to deny or allow the action."
            "If allowed, it can be configured for the default branch, any other branches or all branches",
        ),
        Attr(
            name="applies_to",
            kind="Text",
            label="Applies to",
            description="The objects of the kind that this permission applies to, by their owners",
            enum=PermissionAppliesTo.available_types(),
            default_value=PermissionAppliesTo.ALL_OBJECTS.value,
            order_weight=6000,
        ),
    ],
)

core_global_permission = NodeSchema(
    name="GlobalPermission",
    namespace="Core",
    description="A permission that grants global rights to perform actions in Infrahub",
    label="Global permission",
    include_in_menu=False,
    order_by=["action__value", "decision__value"],
    display_label=(
        "global:{{ action__value | lower }}:{{ decision__value | value_to_permission_decision_name | lower }}"
    ),
    human_friendly_id=["action__value", "decision__value"],
    generate_profile=False,
    inherit_from=[InfrahubKind.BASEPERMISSION],
    branch=BranchSupportType.AGNOSTIC,
    documentation="/deploy-manage/user-management/permissions-roles/overview/",
    attributes=[
        Attr(
            name="action",
            kind="Dropdown",
            description="The global action this permission grants or denies",
            choices=[DropdownChoice(name=permission.value) for permission in GlobalPermissions],
            order_weight=2000,
        ),
        Attr(
            name="decision",
            kind="Number",
            enum=PermissionDecision.available_types(),
            default_value=PermissionDecision.ALLOW_ALL.value,
            order_weight=3000,
            description="Decide to deny or allow the action at a global level",
        ),
    ],
)

core_account_role = NodeSchema(
    name="AccountRole",
    namespace="Core",
    description="A role defines a set of permissions to grant to a group of accounts",
    label="Account role",
    icon="mdi:user-badge",
    include_in_menu=False,
    order_by=["name__value"],
    display_label="name__value",
    human_friendly_id=["name__value"],
    generate_profile=False,
    documentation="/deploy-manage/user-management/permissions-roles/overview/",
    attributes=[Attr(name="name", kind="Text", unique=True)],
    relationships=[
        Rel(
            name="groups",
            peer=InfrahubKind.ACCOUNTGROUP,
            optional=True,
            identifier="role__accountgroups",
            cardinality=Cardinality.MANY,
            kind=RelKind.ATTRIBUTE,
        ),
        Rel(
            name="permissions",
            peer=InfrahubKind.BASEPERMISSION,
            optional=True,
            identifier="role__permissions",
            cardinality=Cardinality.MANY,
            kind=RelKind.ATTRIBUTE,
        ),
    ],
)

core_account_group = NodeSchema(
    name="AccountGroup",
    namespace="Core",
    description="A group of users to manage common permissions",
    label="Account group",
    icon="mdi:account-group",
    include_in_menu=False,
    order_by=["name__value"],
    display_label="name__value",
    human_friendly_id=["name__value"],
    generate_profile=False,
    inherit_from=[InfrahubKind.LINEAGEOWNER, InfrahubKind.LINEAGESOURCE, InfrahubKind.GENERICGROUP],
    branch=BranchSupportType.AGNOSTIC,
    documentation="/deploy-manage/user-management/permissions-roles/manage-accounts-and-permissions/",
    attributes=[
        Attr(
            name="origin",
            kind="Text",
            description="Identity provider name that auto-created this group; null on manual / bootstrap / pre-upgrade groups.",
            optional=True,
            read_only=True,
            allow_override=AllowOverrideType.NONE,
            display=SchemaAttributeDisplay.EXTRA,
        ),
    ],
    relationships=[
        Rel(
            name="roles",
            peer=InfrahubKind.ACCOUNTROLE,
            optional=True,
            identifier="role__accountgroups",
            cardinality=Cardinality.MANY,
            kind=RelKind.ATTRIBUTE,
        ),
    ],
)
