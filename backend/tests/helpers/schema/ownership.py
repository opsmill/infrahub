from infrahub.core.constants import BranchSupportType, InfrahubKind, RelationshipCardinality, RelationshipKind
from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, RelationshipSchema, SchemaRoot

NAME_ATTRIBUTE = AttributeSchema(name="name", kind="Text", unique=True)

# A site has a hierarchy parent only, a device has a Parent relationship only, and a rack has both.
# Only a site has an object template, because the template of a kind with a Parent relationship needs one for the parent.
OWNERSHIP_SCHEMA = SchemaRoot(
    generics=[GenericSchema(name="Location", namespace="Test", hierarchical=True, attributes=[NAME_ATTRIBUTE])],
    nodes=[
        NodeSchema(name="Site", namespace="Test", inherit_from=["TestLocation"], generate_template=True),
        NodeSchema(name="Tenant", namespace="Test", attributes=[NAME_ATTRIBUTE]),
        NodeSchema(
            name="Rack",
            namespace="Test",
            inherit_from=["TestLocation"],
            relationships=[
                RelationshipSchema(
                    name="tenant",
                    peer="TestTenant",
                    kind=RelationshipKind.PARENT,
                    optional=False,
                    cardinality=RelationshipCardinality.ONE,
                )
            ],
        ),
        NodeSchema(
            name="Device",
            namespace="Test",
            attributes=[NAME_ATTRIBUTE],
            relationships=[
                RelationshipSchema(
                    name="rack",
                    peer="TestRack",
                    kind=RelationshipKind.PARENT,
                    optional=False,
                    cardinality=RelationshipCardinality.ONE,
                )
            ],
        ),
    ],
)

MIXED_SUPPORT_SCHEMA = SchemaRoot(
    nodes=[
        NodeSchema(
            name="AwareThing",
            namespace="Test",
            attributes=[
                AttributeSchema(name="name", kind="Text", unique=True),
                AttributeSchema(name="serial", kind="Text", optional=True, branch=BranchSupportType.AGNOSTIC),
            ],
        ),
        NodeSchema(
            name="SharedThing",
            namespace="Test",
            branch=BranchSupportType.AGNOSTIC,
            attributes=[
                AttributeSchema(name="name", kind="Text", unique=True, branch=BranchSupportType.AGNOSTIC),
                AttributeSchema(name="note", kind="Text", optional=True, branch=BranchSupportType.AWARE),
            ],
        ),
    ]
)

# The profile of the generic is branch-aware, and the node that takes it is branch-agnostic.
GENERIC_PROFILE_SCHEMA = SchemaRoot(
    generics=[
        GenericSchema(
            name="Widget", namespace="Test", attributes=[AttributeSchema(name="color", kind="Text", optional=True)]
        )
    ],
    nodes=[
        NodeSchema(
            name="SharedWidget",
            namespace="Test",
            branch=BranchSupportType.AGNOSTIC,
            inherit_from=["TestWidget"],
            attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
        )
    ],
)

# A profile or an object template sets the description and the tags of a router, but not its unique name.
ROUTER_SCHEMA = SchemaRoot(
    nodes=[
        NodeSchema(
            name="Router",
            namespace="Test",
            generate_template=True,
            attributes=[
                AttributeSchema(name="name", kind="Text", unique=True),
                AttributeSchema(name="description", kind="Text", optional=True),
            ],
            relationships=[
                RelationshipSchema(
                    name="tags",
                    peer=InfrahubKind.TAG,
                    kind=RelationshipKind.GENERIC,
                    cardinality=RelationshipCardinality.MANY,
                    optional=True,
                    identifier="router__tags",
                )
            ],
        )
    ]
)
