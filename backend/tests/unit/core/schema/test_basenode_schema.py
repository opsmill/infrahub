from collections.abc import Callable
from dataclasses import dataclass

import pytest

from infrahub.core.schema import AttributePathParsingError, AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.schema.basenode_schema import (
    DefaultFilterChange,
    RewrittenUniquenessConstraint,
    SchemaPathListChange,
    SchemaPathRewrite,
    UniquenessConstraintsChange,
)
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.validators.uniqueness.checker import get_attribute_path_from_string
from infrahub.exceptions import SchemaDerivationError


def _build_node_schema() -> NodeSchema:
    return NodeSchema(
        name="Widget",
        namespace="Testing",
        attributes=[
            AttributeSchema(name="name", kind="Text", unique=True),
            AttributeSchema(name="description", kind="Text", optional=True),
        ],
        relationships=[
            RelationshipSchema(name="owner", peer="TestingPerson", optional=True),
        ],
    )


class TestDiffIdlessElements:
    """Test elements without ids

    elements that are never persisted, e.g. generated relationships, must be
    matched by name and compared by value, exactly like elements with ids.
    """

    def test_identical_idless_elements_produce_no_diff(self) -> None:
        node = _build_node_schema()
        other = node.duplicate()

        diff = node.diff(other=other)

        assert not diff.has_diff

    def test_changed_idless_elements_are_reported_as_changed(self) -> None:
        node = _build_node_schema()
        other = node.duplicate()
        other.get_attribute(name="description").optional = False

        diff = node.diff(other=other)

        attrs_diff = diff.changed["attributes"]
        assert attrs_diff is not None
        assert set(attrs_diff.changed) == {"description"}

    def test_element_only_in_code_is_reported_one_sided(self) -> None:
        node = _build_node_schema()
        other = node.duplicate()
        node.attributes = [attr for attr in node.attributes if attr.name != "description"]

        diff = other.diff(other=node)

        attrs_diff = diff.changed["attributes"]
        assert attrs_diff is not None
        assert set(attrs_diff.added) == {"description"}


class TestUpdateOptionalTextFields:
    def test_empty_string_clears_existing_value(self) -> None:
        node = _build_node_schema()
        node.description = "a real description"
        other = node.duplicate()
        other.description = ""

        node.update(other=other)

        assert node.description is None

    def test_empty_string_on_both_sides_is_left_alone(self) -> None:
        node = _build_node_schema()
        node.description = ""
        other = node.duplicate()

        node.update(other=other)

        assert node.description == ""  # noqa: PLC1901

    def test_empty_string_with_local_none_is_left_alone(self) -> None:
        node = _build_node_schema()
        node.description = None
        other = node.duplicate()
        other.description = ""

        node.update(other=other)

        assert node.description is None


@pytest.mark.parametrize("path", ["name__value__extra", "owner__name__value__extra", "parent__name__value__extra"])
def test_parse_schema_path_rejects_extra_segments(car_person_schema_root: SchemaRoot, path: str) -> None:
    branch = SchemaBranch(cache={}, name="test")
    branch.load_schema(schema=car_person_schema_root)
    node = branch.get_node(name="TestCar")
    node.parent = "TestPerson"

    with pytest.raises(AttributePathParsingError, match=rf"^{path} has too many segments on schema TestCar$"):
        node.parse_schema_path(path=path, schema=branch)


def test_parse_schema_path_accepts_parent_attribute_property(car_person_schema_root: SchemaRoot) -> None:
    branch = SchemaBranch(cache={}, name="test")
    branch.load_schema(schema=car_person_schema_root)
    node = branch.get_node(name="TestCar")
    node.parent = "TestPerson"

    parsed = node.parse_schema_path(path="parent__name__value", schema=branch)

    assert parsed.attribute_schema is not None
    assert parsed.attribute_schema.name == "name"
    assert parsed.attribute_property_name == "value"
    assert parsed.related_schema is not None
    assert parsed.related_schema.kind == "TestPerson"


@pytest.mark.parametrize("path", ["name__value__extra", "name__value__description__value", "owner__name__value"])
def test_uniqueness_checker_rejects_extra_path_segments(path: str) -> None:
    with pytest.raises(ValueError, match=rf"^{path} is not valid on TestingWidget$"):
        get_attribute_path_from_string(path=path, schema=_build_node_schema())


WIDGET_KIND = "TestingWidget"


def _widget_with_path_properties(
    *,
    uniqueness_constraints: list[list[str]],
    human_friendly_id: list[str] | None = None,
    display_labels: list[str] | None = None,
    order_by: list[str] | None = None,
    default_filter: str | None = None,
) -> NodeSchema:
    return NodeSchema(
        name="Widget",
        namespace="Testing",
        attributes=[
            AttributeSchema(name="name", kind="Text"),
            AttributeSchema(name="serial", kind="Text"),
            AttributeSchema(name="description", kind="Text", optional=True),
        ],
        relationships=[RelationshipSchema(name="owner", peer="TestingPerson", optional=True)],
        uniqueness_constraints=uniqueness_constraints,
        human_friendly_id=human_friendly_id,
        display_labels=display_labels,
        order_by=order_by,
        default_filter=default_filter,
    )


def _widget_with_every_path_property() -> NodeSchema:
    return _widget_with_path_properties(
        uniqueness_constraints=[["name__value", "owner__name__value"], ["serial__value"]],
        human_friendly_id=["name__value"],
        display_labels=["serial__value"],
        order_by=["name__value", "serial__value"],
        default_filter="name__value",
    )


@dataclass(frozen=True)
class RewriteSchemaPathsTestCase:
    name: str
    node: Callable[[], NodeSchema]
    deleted_field_names: set[str]
    renamed_field_name_map: dict[str, str]
    kept_properties: set[str]
    expected: SchemaPathRewrite


REWRITE_SCHEMA_PATHS_TEST_CASES: list[RewriteSchemaPathsTestCase] = [
    RewriteSchemaPathsTestCase(
        name="rename_gives_the_values_before_and_after_of_each_property_that_names_the_field",
        node=_widget_with_every_path_property,
        deleted_field_names=set(),
        renamed_field_name_map={"name": "label"},
        kept_properties=set(),
        expected=SchemaPathRewrite(
            kind=WIDGET_KIND,
            uniqueness_constraints=UniquenessConstraintsChange(
                before=[["name__value", "owner__name__value"], ["serial__value"]],
                rewritten=[
                    RewrittenUniquenessConstraint(
                        paths=["label__value", "owner__name__value"],
                        made_from=[["name__value", "owner__name__value"]],
                    ),
                    RewrittenUniquenessConstraint(paths=["serial__value"], made_from=[["serial__value"]]),
                ],
            ),
            human_friendly_id=SchemaPathListChange(before=["name__value"], after=["label__value"]),
            order_by=SchemaPathListChange(
                before=["name__value", "serial__value"], after=["label__value", "serial__value"]
            ),
            default_filter=DefaultFilterChange(before="name__value", after="label__value"),
        ),
    ),
    RewriteSchemaPathsTestCase(
        name="removal_merges_two_constraints_drops_an_emptied_one_and_clears_the_default_filter",
        node=lambda: _widget_with_path_properties(
            uniqueness_constraints=[
                ["name__value", "serial__value"],
                ["name__value", "owner__name__value"],
                ["serial__value"],
            ],
            default_filter="serial__value",
        ),
        deleted_field_names={"serial", "owner"},
        renamed_field_name_map={},
        kept_properties=set(),
        expected=SchemaPathRewrite(
            kind=WIDGET_KIND,
            uniqueness_constraints=UniquenessConstraintsChange(
                before=[["name__value", "serial__value"], ["name__value", "owner__name__value"], ["serial__value"]],
                rewritten=[
                    RewrittenUniquenessConstraint(
                        paths=["name__value"],
                        made_from=[["name__value", "serial__value"], ["name__value", "owner__name__value"]],
                    ),
                ],
            ),
            default_filter=DefaultFilterChange(before="serial__value", after=None),
        ),
    ),
    RewriteSchemaPathsTestCase(
        name="duplicate_constraint_that_names_no_changed_field_removed",
        node=lambda: _widget_with_path_properties(uniqueness_constraints=[["name__value"], ["name__value"]]),
        deleted_field_names=set(),
        renamed_field_name_map={"description": "summary"},
        kept_properties=set(),
        expected=SchemaPathRewrite(
            kind=WIDGET_KIND,
            uniqueness_constraints=UniquenessConstraintsChange(
                before=[["name__value"], ["name__value"]],
                rewritten=[
                    RewrittenUniquenessConstraint(paths=["name__value"], made_from=[["name__value"], ["name__value"]])
                ],
            ),
        ),
    ),
    RewriteSchemaPathsTestCase(
        name="kept_properties_are_not_rewritten",
        node=_widget_with_every_path_property,
        deleted_field_names=set(),
        renamed_field_name_map={"name": "label"},
        kept_properties={"uniqueness_constraints", "human_friendly_id", "default_filter"},
        expected=SchemaPathRewrite(
            kind=WIDGET_KIND,
            order_by=SchemaPathListChange(
                before=["name__value", "serial__value"], after=["label__value", "serial__value"]
            ),
        ),
    ),
    RewriteSchemaPathsTestCase(
        name="field_that_no_path_property_names_renamed",
        node=_widget_with_every_path_property,
        deleted_field_names={"description"},
        renamed_field_name_map={},
        kept_properties=set(),
        expected=SchemaPathRewrite(kind=WIDGET_KIND),
    ),
    RewriteSchemaPathsTestCase(
        name="no_field_removed_or_renamed",
        node=_widget_with_every_path_property,
        deleted_field_names=set(),
        renamed_field_name_map={},
        kept_properties=set(),
        expected=SchemaPathRewrite(kind=WIDGET_KIND),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REWRITE_SCHEMA_PATHS_TEST_CASES])
def test_rewrite_schema_paths_returns_the_properties_it_changes_and_leaves_the_node_unchanged(
    test_case: RewriteSchemaPathsTestCase,
) -> None:
    node = test_case.node()
    node_before = node.model_dump()

    rewrite = node.rewrite_schema_paths(
        deleted_field_names=test_case.deleted_field_names,
        renamed_field_name_map=test_case.renamed_field_name_map,
        kept_properties=test_case.kept_properties,
    )

    assert rewrite == test_case.expected
    assert node.model_dump() == node_before


@dataclass(frozen=True)
class RefusedChangeTestCase:
    name: str
    build: Callable[[], object]
    rule: str


REFUSED_CHANGE_TEST_CASES: list[RefusedChangeTestCase] = [
    RefusedChangeTestCase(
        name="list_of_schema_paths_with_equal_values",
        build=lambda: SchemaPathListChange(before=["name__value"], after=["name__value"]),
        rule=r"A change of a list of schema paths holds two different values",
    ),
    RefusedChangeTestCase(
        name="default_filter_with_equal_values",
        build=lambda: DefaultFilterChange(before="name__value", after="name__value"),
        rule=r"A change of a default filter holds two different values",
    ),
    RefusedChangeTestCase(
        name="uniqueness_constraints_with_equal_values",
        build=lambda: UniquenessConstraintsChange(
            before=[["name__value"]],
            rewritten=[RewrittenUniquenessConstraint(paths=["name__value"], made_from=[["name__value"]])],
        ),
        rule=r"A change of the uniqueness constraints holds two different values",
    ),
    RefusedChangeTestCase(
        name="rewritten_constraint_made_from_no_constraint",
        build=lambda: UniquenessConstraintsChange(
            before=[["name__value"]],
            rewritten=[RewrittenUniquenessConstraint(paths=["label__value"], made_from=[])],
        ),
        rule=(
            r"The rewritten uniqueness constraint \['label__value'\] is made from one or more constraints before the "
            r"rewrite"
        ),
    ),
    RefusedChangeTestCase(
        name="rewritten_constraint_made_from_a_constraint_that_is_not_before",
        build=lambda: UniquenessConstraintsChange(
            before=[["name__value"]],
            rewritten=[RewrittenUniquenessConstraint(paths=["label__value"], made_from=[["serial__value"]])],
        ),
        rule=(
            r"The rewritten uniqueness constraint \['label__value'\] is made from one or more constraints before the "
            r"rewrite"
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REFUSED_CHANGE_TEST_CASES])
def test_a_change_of_a_path_property_refuses_values_that_break_its_rules(test_case: RefusedChangeTestCase) -> None:
    with pytest.raises(
        SchemaDerivationError,
        match=(
            rf"^{test_case.rule}\. This is an error in Infrahub, not in the schema\. "
            r"Report it together with the schema that was being processed\.$"
        ),
    ):
        test_case.build()
