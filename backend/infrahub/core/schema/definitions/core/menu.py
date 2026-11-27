from infrahub.core.constants import (
    NAMESPACE_REGEX,
)

from ...attribute_schema import AttributeSchema as Attr
from ...generic_schema import GenericSchema
from ...node_schema import NodeSchema

generic_menu_item = GenericSchema(
    name="Menu",
    namespace="Core",
    include_in_menu=False,
    description="Element of the Menu",
    label="Menu",
    hierarchical=True,
    human_friendly_id=["namespace__value", "name__value"],
    display_label="label__value",
    generate_profile=False,
    restricted_namespaces=["Core"],
    documentation="/menu/overview/",
    attributes=[
        Attr(
            name="namespace",
            kind="Text",
            description="Namespace for the menu item",
            regex=NAMESPACE_REGEX,
            order_weight=1000,
        ),
        Attr(name="name", kind="Text", order_weight=1000),
        Attr(name="label", kind="Text", optional=True, order_weight=2000),
        Attr(
            name="kind",
            kind="Text",
            description="Kind of object this menu item links to",
            optional=True,
            order_weight=2500,
        ),
        Attr(name="path", kind="Text", description="URL path for the menu item", optional=True, order_weight=2500),
        Attr(name="description", kind="Text", optional=True, order_weight=3000),
        Attr(
            name="icon", kind="Text", description="Icon identifier for the menu item", optional=True, order_weight=4000
        ),
        Attr(
            name="protected",
            kind="Boolean",
            description="Whether the menu item is protected from modification",
            default_value=False,
            read_only=True,
            order_weight=5000,
        ),
        Attr(
            name="order_weight",
            kind="Number",
            description="Ordering weight for menu item placement",
            default_value=2000,
            order_weight=6000,
        ),
        Attr(
            name="required_permissions",
            kind="List",
            description="List of permissions required to view this menu item",
            optional=True,
            order_weight=7000,
        ),
        Attr(
            name="section",
            kind="Text",
            description="Section where the menu item appears",
            enum=["object", "internal"],
            default_value="object",
            order_weight=8000,
        ),
        Attr(
            name="collapsed",
            kind="Boolean",
            description="Whether the menu item starts collapsed when it is a nested group in the object menu",
            default_value=False,
            order_weight=9000,
        ),
    ],
)

menu_item = NodeSchema(
    name="MenuItem",
    namespace="Core",
    include_in_menu=False,
    description="Menu Item",
    label="Menu Item",
    inherit_from=["CoreMenu"],
    generate_profile=False,
    documentation="/menu/overview/",
)
