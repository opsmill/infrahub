from infrahub.core.constants import (
    BranchSupportType,
    InfrahubKind,
    RelationshipDeleteBehavior,
    Severity,
    ValidatorConclusion,
)
from infrahub.core.constants import RelationshipCardinality as Cardinality
from infrahub.core.constants import RelationshipKind as RelKind

from ...attribute_schema import AttributeSchema as Attr
from ...node_schema import NodeSchema
from ...relationship_schema import (
    RelationshipSchema as Rel,
)

core_check_definition = NodeSchema(
    name="CheckDefinition",
    namespace="Core",
    description="Defines a user-defined check that validates data in a proposed change",
    include_in_menu=False,
    icon="mdi:check-all",
    label="Check Definition",
    default_filter="name__value",
    order_by=["name__value"],
    display_label="name__value",
    branch=BranchSupportType.AWARE,
    uniqueness_constraints=[["name__value"]],
    generate_profile=False,
    inherit_from=[InfrahubKind.TASKTARGET],
    documentation="/checks/overview/",
    attributes=[
        Attr(name="name", kind="Text", unique=True),
        Attr(name="description", kind="Text", optional=True),
        Attr(name="file_path", kind="Text", description="Path to the Python file containing the check class"),
        Attr(name="class_name", kind="Text", description="Name of the Python class implementing the check"),
        Attr(
            name="timeout",
            kind="Number",
            description="Maximum execution time in seconds before the check times out",
            default_value=60,
        ),
        Attr(name="parameters", kind="JSON", description="Additional parameters to pass to the check", optional=True),
        Attr(
            name="fingerprint",
            kind="Text",
            description="Content hash of the definition's inputs, recomputed on each import",
            optional=True,
        ),
        Attr(
            name="dependencies",
            kind="List",
            description="Canonical repository paths the check depends on: its Python file and the files under watch",
            optional=True,
        ),
        Attr(
            name="dependencies_complete",
            kind="Boolean",
            description="True when the dependency closure can be trusted. False when auto-detection found unresolved references.",
            optional=True,
        ),
    ],
    relationships=[
        Rel(
            name="repository",
            peer=InfrahubKind.GENERICREPOSITORY,
            kind=RelKind.ATTRIBUTE,
            cardinality=Cardinality.ONE,
            identifier="check_definition__repository",
            optional=False,
        ),
        Rel(
            name="query",
            peer=InfrahubKind.GRAPHQLQUERY,
            kind=RelKind.ATTRIBUTE,
            identifier="check_definition__graphql_query",
            cardinality=Cardinality.ONE,
            optional=True,
        ),
        Rel(
            name="targets",
            peer=InfrahubKind.GENERICGROUP,
            kind=RelKind.ATTRIBUTE,
            identifier="check_definition___group",
            cardinality=Cardinality.ONE,
            optional=True,
        ),
        Rel(
            name="tags",
            peer=InfrahubKind.TAG,
            kind=RelKind.ATTRIBUTE,
            optional=True,
            cardinality=Cardinality.MANY,
        ),
        Rel(
            name="instances",
            peer=InfrahubKind.CHECKINSTANCE,
            identifier="check_instance__check_definition",
            kind=RelKind.GENERIC,
            cardinality=Cardinality.MANY,
            optional=True,
            on_delete=RelationshipDeleteBehavior.CASCADE,
        ),
        Rel(
            name="validators",
            peer=InfrahubKind.USERVALIDATOR,
            kind=RelKind.GENERIC,
            cardinality=Cardinality.MANY,
            optional=True,
            on_delete=RelationshipDeleteBehavior.CASCADE,
        ),
    ],
)

core_check_instance = NodeSchema(
    name="CheckInstance",
    namespace="Core",
    description="The last result of a check definition for one object, or for a global check, on one branch",
    label="Check Instance",
    include_in_menu=False,
    icon="mdi:check-circle-outline",
    default_filter="name__value",
    order_by=["name__value"],
    display_label="name__value",
    branch=BranchSupportType.LOCAL,
    generate_profile=False,
    inherit_from=[InfrahubKind.TASKTARGET],
    documentation="/checks/overview/",
    attributes=[
        Attr(name="name", kind="Text"),
        Attr(
            name="conclusion",
            kind="Text",
            description="Outcome of the last run",
            enum=ValidatorConclusion.available_types(),
            default_value=ValidatorConclusion.UNKNOWN.value,
        ),
        Attr(
            name="severity",
            kind="Text",
            description="Severity of the last run",
            enum=Severity.available_types(),
            default_value=Severity.INFO.value,
        ),
        Attr(name="message", kind="TextArea", description="Message of the last run", optional=True),
        Attr(name="last_run_at", kind="DateTime", description="Time the last run finished", optional=True),
    ],
    relationships=[
        Rel(
            name="object",
            peer=InfrahubKind.NODE,
            kind=RelKind.ATTRIBUTE,
            identifier="check_instance__node",
            cardinality=Cardinality.ONE,
            optional=True,
        ),
        Rel(
            name="definition",
            peer=InfrahubKind.CHECKDEFINITION,
            kind=RelKind.ATTRIBUTE,
            identifier="check_instance__check_definition",
            cardinality=Cardinality.ONE,
            optional=False,
        ),
    ],
)
