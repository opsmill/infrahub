from infrahub.core.constants import RelationshipCardinality, RelationshipKind
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema

ROUTER_KIND = "TestingRouter"
PORT_KIND = "TestingPort"
SITE_KIND = "TestingSite"
LABEL_KIND = "TestingLabel"

ROUTER = NodeSchema(
    name="Router",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    human_friendly_id=["name__value"],
    generate_template=True,
    attributes=[
        AttributeSchema(name="name", kind="Text", unique=True),
        AttributeSchema(name="description", kind="Text", optional=True),
    ],
    relationships=[
        RelationshipSchema(
            name="ports",
            peer=PORT_KIND,
            identifier="router__ports",
            kind=RelationshipKind.COMPONENT,
            cardinality=RelationshipCardinality.MANY,
            optional=True,
        ),
        RelationshipSchema(
            name="site",
            peer=SITE_KIND,
            identifier="router__site",
            kind=RelationshipKind.ATTRIBUTE,
            cardinality=RelationshipCardinality.ONE,
            optional=True,
        ),
        RelationshipSchema(
            name="tags",
            peer=LABEL_KIND,
            identifier="router__tags",
            kind=RelationshipKind.ATTRIBUTE,
            cardinality=RelationshipCardinality.MANY,
            optional=True,
        ),
    ],
)

PORT = NodeSchema(
    name="Port",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    uniqueness_constraints=[["router", "name__value"]],
    attributes=[AttributeSchema(name="name", kind="Text")],
    relationships=[
        RelationshipSchema(
            name="router",
            peer=ROUTER_KIND,
            identifier="router__ports",
            kind=RelationshipKind.PARENT,
            cardinality=RelationshipCardinality.ONE,
            optional=False,
        ),
    ],
)

SITE = NodeSchema(
    name="Site",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    relationships=[
        RelationshipSchema(
            name="routers",
            peer=ROUTER_KIND,
            identifier="router__site",
            cardinality=RelationshipCardinality.MANY,
            optional=True,
        ),
    ],
)

LABEL = NodeSchema(
    name="Label",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
)
