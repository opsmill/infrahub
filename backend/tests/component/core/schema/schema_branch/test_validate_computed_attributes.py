import pytest

from infrahub.computed_attribute.constants import VALID_KINDS, VALID_PYTHON_TRANSFORM_KINDS
from infrahub.core.constants import ComputedAttributeKind, RelationshipCardinality
from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.schema.computed_attribute import ComputedAttribute
from infrahub.core.schema.schema_branch import SchemaBranch


@pytest.mark.parametrize(
    ("schema_root", "expected_error"),
    [
        pytest.param(
            SchemaRoot(
                generics=[
                    GenericSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                read_only=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.JINJA2, jinja2_template="n/a"
                                ),
                            ),
                        ],
                    ),
                    GenericSchema(
                        name="Robot",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                read_only=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.JINJA2, jinja2_template="n/a"
                                ),
                            ),
                        ],
                    ),
                ],
                nodes=[
                    NodeSchema(
                        name="Cyborg",
                        namespace="Testing",
                        inherit_from=["TestingPerson", "TestingRobot"],
                    ),
                ],
            ),
            "TestingCyborg: 'computed' is declared as a computed attribute from multiple generics ['TestingPerson', 'TestingRobot']",
            id="jinja2_on_multiple_generics",
        ),
        pytest.param(
            SchemaRoot(
                generics=[
                    GenericSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                read_only=True,
                                optional=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.TRANSFORM_PYTHON, transform="ComputedPerson"
                                ),
                            ),
                        ],
                    ),
                    GenericSchema(
                        name="Robot",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                read_only=True,
                                optional=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.TRANSFORM_PYTHON, transform="ComputedRobot"
                                ),
                            ),
                        ],
                    ),
                ],
                nodes=[
                    NodeSchema(
                        name="Cyborg",
                        namespace="Testing",
                        inherit_from=["TestingPerson", "TestingRobot"],
                    ),
                ],
            ),
            "TestingCyborg: 'computed' is declared as a computed attribute from multiple generics ['TestingPerson', 'TestingRobot']",
            id="transform_on_multiple_generics",
        ),
        pytest.param(
            SchemaRoot(
                nodes=[
                    NodeSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                computed_attribute=ComputedAttribute(kind=ComputedAttributeKind.JINJA2),
                            ),
                        ],
                    ),
                ],
            ),
            "TestingPerson: Attribute 'computed' is a computed attribute but not marked as read_only",
            id="missing_read_only",
        ),
        pytest.param(
            SchemaRoot(
                nodes=[
                    NodeSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                read_only=True,
                                computed_attribute=ComputedAttribute(kind=ComputedAttributeKind.JINJA2),
                            ),
                        ],
                    ),
                ],
            ),
            "TestingPerson: Attribute 'computed' is a computed jinja2 attribute but no logic is defined",
            id="logic_missing",
        ),
        pytest.param(
            SchemaRoot(
                nodes=[
                    NodeSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                read_only=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.JINJA2,
                                    jinja2_template="{{ name__value }} {% include 'index.html' %}",
                                ),
                            ),
                        ],
                    ),
                ],
            ),
            "TestingPerson: Attribute 'computed' is assigned by a jinja2 template, but has an invalid template: These operations are forbidden for string based templates: ['Call', 'Import', 'Include']",  # noqa:E501
            id="template_invalid_format",
        ),
        pytest.param(
            SchemaRoot(
                nodes=[
                    NodeSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                read_only=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.JINJA2,
                                    jinja2_template="{{ name__value }}-{{ fullname__value }}",
                                ),
                            ),
                        ],
                    ),
                ],
            ),
            "TestingPerson: Attribute 'computed' the 'fullname__value' variable is not found within the schema path",
            id="macro_invalid_path",
        ),
        pytest.param(
            SchemaRoot(
                nodes=[
                    NodeSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                        ],
                    ),
                    NodeSchema(
                        name="Dog",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                read_only=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.JINJA2,
                                    jinja2_template="{{ owner__fullname__value }}'s {{ name__value }}",
                                ),
                            ),
                        ],
                        relationships=[
                            RelationshipSchema(
                                name="owner", peer="TestingPerson", cardinality=RelationshipCardinality.ONE
                            )
                        ],
                    ),
                ],
            ),
            "TestingDog: Attribute 'computed' the 'owner__fullname__value' variable is not found within the schema path",
            id="invalid_related_path",
        ),
        pytest.param(
            SchemaRoot(
                nodes=[
                    NodeSchema(
                        name="Region",
                        namespace="Testing",
                        attributes=[AttributeSchema(name="name", kind="Text")],
                    ),
                    NodeSchema(
                        name="Site",
                        namespace="Testing",
                        attributes=[AttributeSchema(name="name", kind="Text")],
                        relationships=[
                            RelationshipSchema(
                                name="region", peer="TestingRegion", cardinality=RelationshipCardinality.ONE
                            )
                        ],
                    ),
                    NodeSchema(
                        name="Building",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                read_only=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.JINJA2,
                                    jinja2_template="{{ site__region__name__value }}",
                                ),
                            ),
                        ],
                        relationships=[
                            RelationshipSchema(name="site", peer="TestingSite", cardinality=RelationshipCardinality.ONE)
                        ],
                    ),
                ],
            ),
            "TestingBuilding: Attribute 'computed' the 'site__region__name__value' variable is not found within the schema path",
            id="multi_hop_relationship_path",
        ),
        pytest.param(
            SchemaRoot(
                nodes=[
                    NodeSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                read_only=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.JINJA2,
                                    jinja2_template="{{ name__value }}-{{ computed__value }}",
                                ),
                            ),
                        ],
                    ),
                ],
            ),
            "TestingPerson: Attribute 'computed' the 'computed__value' variable is a reference to itself",
            id="self_reference",
        ),
        pytest.param(
            SchemaRoot(
                nodes=[
                    NodeSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Number",
                                read_only=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.JINJA2, jinja2_template="{{ name__value }}"
                                ),
                            ),
                        ],
                    ),
                ],
            ),
            f"TestingPerson: Attribute 'computed' is a computed attribute only {VALID_KINDS!r} kinds are supported.",
            id="wrong_kind",
        ),
        pytest.param(
            SchemaRoot(
                nodes=[
                    NodeSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                read_only=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.TRANSFORM_PYTHON, transform="my_transform"
                                ),
                            ),
                        ],
                    ),
                ],
            ),
            "TestingPerson: Attribute 'computed' is a computed transform, it can't be mandatory",
            id="required_transform",
        ),
        pytest.param(
            SchemaRoot(
                nodes=[
                    NodeSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(name="name", kind="Text"),
                            AttributeSchema(
                                name="computed",
                                kind="Boolean",
                                read_only=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.JINJA2, jinja2_template="{{ name__value }}"
                                ),
                            ),
                        ],
                    ),
                ],
            ),
            f"TestingPerson: Attribute 'computed' is a computed attribute only {VALID_KINDS!r} kinds are supported.",
            id="boolean_jinja2",
        ),
        pytest.param(
            SchemaRoot(
                nodes=[
                    NodeSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(name="name", kind="Text"),
                            AttributeSchema(
                                name="computed",
                                kind="Number",
                                read_only=True,
                                optional=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.TRANSFORM_PYTHON, transform="my_transform"
                                ),
                            ),
                        ],
                    ),
                ],
            ),
            f"TestingPerson: Attribute 'computed' is a computed attribute only {VALID_PYTHON_TRANSFORM_KINDS!r} kinds are supported.",
            id="wrong_kind_transform",
        ),
        pytest.param(
            SchemaRoot(
                nodes=[
                    NodeSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                read_only=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.JINJA2,
                                    jinja2_template="{{ name__value | pprint }}",
                                ),
                            ),
                        ],
                    ),
                ],
            ),
            "TestingPerson: Attribute 'computed' is assigned by a jinja2 template, but has an invalid template: The 'pprint' filter isn't allowed to be used",  # noqa:E501
            id="template_invalid_format",
        ),
        pytest.param(
            SchemaRoot(
                nodes=[
                    NodeSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                read_only=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.JINJA2,
                                    jinja2_template="{{ name__value | artifact_content }}",
                                ),
                            ),
                        ],
                    ),
                ],
            ),
            "TestingPerson: Attribute 'computed' is assigned by a jinja2 template, but has an invalid template: The 'artifact_content' filter isn't allowed to be used",  # noqa:E501
            id="artifact_content_blocked_in_core",
        ),
        pytest.param(
            SchemaRoot(
                nodes=[
                    NodeSchema(
                        name="Person",
                        namespace="Testing",
                        attributes=[
                            AttributeSchema(
                                name="name",
                                kind="Text",
                            ),
                            AttributeSchema(
                                name="computed",
                                kind="Text",
                                read_only=True,
                                computed_attribute=ComputedAttribute(
                                    kind=ComputedAttributeKind.JINJA2,
                                    jinja2_template="{{ name__value | file_object_content }}",
                                ),
                            ),
                        ],
                    ),
                ],
            ),
            "TestingPerson: Attribute 'computed' is assigned by a jinja2 template, but has an invalid template: The 'file_object_content' filter isn't allowed to be used",  # noqa:E501
            id="file_object_content_blocked_in_core",
        ),
    ],
)
async def test_schema_computed_attribute_violations(schema_root: SchemaRoot, expected_error: str) -> None:
    schema = SchemaBranch(cache={}, name="test")
    schema.load_schema(schema=schema_root)

    with pytest.raises(ValueError) as exc:
        schema.process()

    assert str(exc.value) == expected_error


@pytest.mark.parametrize("attribute_kind", ["Boolean", "Checkbox"])
async def test_schema_accepts_a_boolean_computed_by_a_python_transform(attribute_kind: str) -> None:
    schema = SchemaBranch(cache={}, name="test")
    schema.load_schema(
        schema=SchemaRoot(
            nodes=[
                NodeSchema(
                    name="Device",
                    namespace="Testing",
                    attributes=[
                        AttributeSchema(name="name", kind="Text"),
                        AttributeSchema(
                            name="has_redundant_modules",
                            kind=attribute_kind,
                            read_only=True,
                            optional=True,
                            computed_attribute=ComputedAttribute(
                                kind=ComputedAttributeKind.TRANSFORM_PYTHON, transform="module_count"
                            ),
                        ),
                    ],
                ),
            ],
        )
    )

    schema.process()

    assert schema.computed_attributes.get_python_transform_attribute("TestingDevice", "has_redundant_modules")
