from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from typing import Any

import pytest
from pydantic import ValidationError

from infrahub.core.constants import DEFAULT_KIND_MAX_LENGTH, DEFAULT_KIND_MIN_LENGTH, HashableModelState
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.definitions.internal import base_node_schema
from infrahub.core.schema.schema_branch import SchemaBranch
from tests.helpers.schema.lag_interface import LAG_SCHEMA

GENERIC_KIND = "InfraLagInterface"
L2_KIND = "InfraLagInterfaceL2"
L2_INDEX = 0


def exact_message(message: str) -> str:
    return f"^{re.escape(message)}$"


def _processed_branch(schema: dict[str, Any]) -> SchemaBranch:
    schema_branch = SchemaBranch(cache={}, name="main")
    schema_branch.load_schema(schema=SchemaRoot(**schema))
    schema_branch.process()
    return schema_branch


def _lag_schema_with_generic_sections(sections: list[dict[str, Any]]) -> dict[str, Any]:
    schema = copy.deepcopy(LAG_SCHEMA)
    schema["generics"][0]["sections"].extend(sections)
    return schema


def _lag_schema_with_generic_attribute_section(attribute_name: str, section: str) -> dict[str, Any]:
    schema = copy.deepcopy(LAG_SCHEMA)
    attribute = next(
        attribute for attribute in schema["generics"][0]["attributes"] if attribute["name"] == attribute_name
    )
    attribute["section"] = section
    return schema


def _lag_schema_with_l2_field(field_list: str, field: dict[str, Any]) -> dict[str, Any]:
    schema = copy.deepcopy(LAG_SCHEMA)
    schema["nodes"][L2_INDEX][field_list] = [field]
    return schema


def _lag_schema_with_l2_sections(sections: list[dict[str, Any]]) -> dict[str, Any]:
    schema = copy.deepcopy(LAG_SCHEMA)
    schema["nodes"][L2_INDEX]["sections"] = sections
    return schema


def _lag_schema_with_unweighted_section(section: dict[str, Any]) -> dict[str, Any]:
    schema = _lag_schema_with_generic_sections([section])
    for attribute in schema["generics"][0]["attributes"]:
        if attribute["name"] == "lacp_mode":
            attribute["section"] = section["name"]
    return schema


OWN_TAB_RELATIONSHIP: dict[str, Any] = {
    "name": "members",
    "peer": GENERIC_KIND,
    "cardinality": "many",
    "optional": True,
    "identifier": "lag_members",
}


@dataclass(frozen=True)
class RefusedSectionCase:
    name: str
    schema: dict[str, Any]
    message: str


@dataclass(frozen=True)
class AcceptedSectionCase:
    name: str
    schema: dict[str, Any]
    kind: str
    section_names: list[str]
    """Names of the sections the kind carries after processing, in order."""


REFUSED_SECTION_CASES = [
    RefusedSectionCase(
        name="attribute_referencing_an_undeclared_section",
        schema=_lag_schema_with_l2_field(
            field_list="attributes",
            field={"name": "mtu", "kind": "Number", "optional": True, "section": "layer4"},
        ),
        message=f"{L2_KIND}.attributes.mtu.section: section 'layer4' is not declared on {L2_KIND}",
    ),
    RefusedSectionCase(
        name="relationship_referencing_an_undeclared_section",
        schema=_lag_schema_with_l2_field(
            field_list="relationships",
            field={
                "name": "sub_interfaces",
                "peer": GENERIC_KIND,
                "kind": "Attribute",
                "cardinality": "many",
                "optional": True,
                "section": "layer4",
            },
        ),
        message=f"{L2_KIND}.relationships.sub_interfaces.section: section 'layer4' is not declared on {L2_KIND}",
    ),
    RefusedSectionCase(
        name="generic_attribute_referencing_an_undeclared_section",
        schema=_lag_schema_with_generic_attribute_section(attribute_name="lacp_rate", section="lacpp"),
        message=f"{GENERIC_KIND}.attributes.lacp_rate.section: section 'lacpp' is not declared on {GENERIC_KIND}",
    ),
    RefusedSectionCase(
        name="duplicate_section_names",
        schema=_lag_schema_with_generic_sections([{"name": "lacp", "label": "Link aggregation"}]),
        message=f"{GENERIC_KIND}.sections: section names must be unique, duplicate 'lacp'",
    ),
    RefusedSectionCase(
        name="duplicate_section_names_on_a_node_with_a_generic",
        schema=_lag_schema_with_l2_sections(
            [{"name": "extra", "label": "Extra"}, {"name": "extra", "label": "Extra again"}]
        ),
        message=f"{L2_KIND}.sections: section names must be unique, duplicate 'extra'",
    ),
    RefusedSectionCase(
        name="attribute_referencing_an_undeclared_advanced_section",
        schema=_lag_schema_with_generic_attribute_section(attribute_name="lacp_rate", section="advanced"),
        message=f"{GENERIC_KIND}.attributes.lacp_rate.section: section 'advanced' is not declared on {GENERIC_KIND}",
    ),
    RefusedSectionCase(
        name="declaring_the_details_section",
        schema=_lag_schema_with_generic_sections([{"name": "details", "label": "General"}]),
        message=f"{GENERIC_KIND}.sections: 'details' is a built-in section and cannot be declared",
    ),
    RefusedSectionCase(
        name="declaring_a_section_with_the_builtin_prefix",
        schema=_lag_schema_with_generic_sections([{"name": "builtin_x", "label": "X"}]),
        message=f"{GENERIC_KIND}.sections: 'builtin_x' starts with the reserved prefix 'builtin_' and cannot be declared",
    ),
    RefusedSectionCase(
        name="declaring_the_profile_section_on_a_node",
        schema=_lag_schema_with_l2_sections([{"name": "builtin_profile", "label": "Profile"}]),
        message=f"{L2_KIND}.sections: 'builtin_profile' starts with the reserved prefix 'builtin_' and cannot be declared",
    ),
    RefusedSectionCase(
        name="attribute_referencing_the_profile_section_on_a_node",
        schema=_lag_schema_with_l2_field(
            field_list="attributes",
            field={"name": "mtu", "kind": "Number", "optional": True, "section": "builtin_profile"},
        ),
        message=f"{L2_KIND}.attributes.mtu.section: section 'builtin_profile' is not declared on {L2_KIND}",
    ),
    RefusedSectionCase(
        name="declaring_the_template_section_on_a_node",
        schema=_lag_schema_with_l2_sections([{"name": "builtin_template", "label": "Template"}]),
        message=f"{L2_KIND}.sections: 'builtin_template' starts with the reserved prefix 'builtin_' and cannot be declared",
    ),
    RefusedSectionCase(
        name="attribute_referencing_the_template_section_on_a_node",
        schema=_lag_schema_with_l2_field(
            field_list="attributes",
            field={"name": "mtu", "kind": "Number", "optional": True, "section": "builtin_template"},
        ),
        message=f"{L2_KIND}.attributes.mtu.section: section 'builtin_template' is not declared on {L2_KIND}",
    ),
    RefusedSectionCase(
        name="collapsed_section_that_is_not_collapsible",
        schema=_lag_schema_with_generic_sections(
            [{"name": "summary", "label": "Summary", "collapsible": False, "collapsed": True}]
        ),
        message=f"{GENERIC_KIND}.sections.summary: collapsed requires collapsible",
    ),
    RefusedSectionCase(
        name="component_relationship_of_cardinality_many_in_a_section",
        schema=_lag_schema_with_l2_field(
            field_list="relationships",
            field={**OWN_TAB_RELATIONSHIP, "kind": "Component", "section": "layer2"},
        ),
        message=(
            f"{L2_KIND}.relationships.members.section: a relationship of kind Component with cardinality many "
            "has its own tab and cannot be in section 'layer2'"
        ),
    ),
    RefusedSectionCase(
        name="generic_relationship_of_cardinality_many_in_a_section",
        schema=_lag_schema_with_l2_field(
            field_list="relationships",
            field={**OWN_TAB_RELATIONSHIP, "kind": "Generic", "section": "layer2"},
        ),
        message=(
            f"{L2_KIND}.relationships.members.section: a relationship of kind Generic with cardinality many "
            "has its own tab and cannot be in section 'layer2'"
        ),
    ),
]

ACCEPTED_SECTION_CASES = [
    AcceptedSectionCase(
        name="section_named_like_an_attribute",
        schema=_lag_schema_with_generic_sections([{"name": "mtu", "label": "MTU", "order_weight": 400}]),
        kind=GENERIC_KIND,
        section_names=["details", "lacp", "layer2", "layer3", "mtu"],
    ),
    AcceptedSectionCase(
        name="declared_section_with_no_field",
        schema=_lag_schema_with_generic_sections([{"name": "spare", "label": "Spare", "order_weight": 400}]),
        kind=L2_KIND,
        section_names=["details", "lacp", "layer2", "layer3", "spare"],
    ),
    AcceptedSectionCase(
        name="section_with_a_negative_order_weight",
        schema=_lag_schema_with_generic_sections([{"name": "summary", "label": "Summary", "order_weight": -50}]),
        kind=L2_KIND,
        section_names=["details", "lacp", "layer2", "layer3", "summary"],
    ),
    AcceptedSectionCase(
        name="section_that_is_not_collapsible",
        schema=_lag_schema_with_generic_sections([{"name": "summary", "label": "Summary", "collapsible": False}]),
        kind=L2_KIND,
        section_names=["details", "lacp", "layer2", "layer3", "summary"],
    ),
    AcceptedSectionCase(
        name="section_without_order_weight",
        schema=_lag_schema_with_unweighted_section({"name": "monitoring", "label": "Monitoring"}),
        kind=GENERIC_KIND,
        section_names=["details", "lacp", "layer2", "layer3", "monitoring"],
    ),
    AcceptedSectionCase(
        name="attribute_in_the_details_section",
        schema=_lag_schema_with_l2_field(
            field_list="attributes",
            field={"name": "mtu", "kind": "Number", "optional": True, "section": "details"},
        ),
        kind=L2_KIND,
        section_names=["details", "lacp", "layer2", "layer3"],
    ),
    AcceptedSectionCase(
        name="component_relationship_of_cardinality_many_in_details",
        schema=_lag_schema_with_l2_field(
            field_list="relationships",
            field={**OWN_TAB_RELATIONSHIP, "kind": "Component", "section": "details"},
        ),
        kind=L2_KIND,
        section_names=["details", "lacp", "layer2", "layer3"],
    ),
    AcceptedSectionCase(
        name="component_relationship_of_cardinality_one_in_a_section",
        schema=_lag_schema_with_l2_field(
            field_list="relationships",
            field={**OWN_TAB_RELATIONSHIP, "kind": "Component", "cardinality": "one", "section": "layer2"},
        ),
        kind=L2_KIND,
        section_names=["details", "lacp", "layer2", "layer3"],
    ),
    AcceptedSectionCase(
        name="section_name_of_the_attribute_name_maximum_length",
        schema=_lag_schema_with_generic_sections(
            [{"name": "a" * DEFAULT_KIND_MAX_LENGTH, "label": "Long", "order_weight": 400}]
        ),
        kind=L2_KIND,
        section_names=["details", "lacp", "layer2", "layer3", "a" * DEFAULT_KIND_MAX_LENGTH],
    ),
]


@pytest.mark.parametrize("case", REFUSED_SECTION_CASES, ids=lambda case: case.name)
def test_section_declaration_is_refused(case: RefusedSectionCase) -> None:
    with pytest.raises(ValueError, match=exact_message(case.message)):
        _processed_branch(schema=case.schema)


@pytest.mark.parametrize("case", ACCEPTED_SECTION_CASES, ids=lambda case: case.name)
def test_section_declaration_is_accepted(case: AcceptedSectionCase) -> None:
    schema_branch = _processed_branch(schema=case.schema)

    node = schema_branch.get(name=case.kind, duplicate=False)
    assert [section.name for section in node.sections] == case.section_names


def test_reference_to_an_undeclared_section_is_kept_when_unknown_sections_are_accepted() -> None:
    schema_branch = SchemaBranch(cache={}, name="main")
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    schema_branch.load_schema(
        schema=SchemaRoot(**_lag_schema_with_generic_attribute_section(attribute_name="lacp_rate", section="advanced"))
    )

    schema_branch.process(accept_unknown_sections=True)

    generic = schema_branch.get(name=GENERIC_KIND, duplicate=False)
    profile = schema_branch.get(name=f"Profile{L2_KIND}", duplicate=False)
    assert generic.get_attribute(name="lacp_rate").section == "advanced"
    assert profile.get_attribute(name="lacp_rate").section == "advanced"


def test_section_name_shorter_than_the_attribute_name_minimum_is_refused() -> None:
    schema = _lag_schema_with_generic_sections([{"name": "l2", "label": "Layer 2 short"}])

    with pytest.raises(ValidationError, match=f"String should have at least {DEFAULT_KIND_MIN_LENGTH} characters"):
        _processed_branch(schema=schema)


def _processed_branch_with_l2_template() -> SchemaBranch:
    schema = copy.deepcopy(LAG_SCHEMA)
    schema["nodes"][L2_INDEX]["generate_template"] = True
    schema_branch = SchemaBranch(cache={}, name="main")
    schema_branch.load_schema(schema=SchemaRoot(**internal_schema))
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    schema_branch.load_schema(schema=SchemaRoot(**schema))
    schema_branch.process()
    return schema_branch


def test_generated_profile_shows_its_own_attributes_in_a_profile_section_above_details() -> None:
    schema_branch = _processed_branch_with_l2_template()

    profile = schema_branch.get(name=f"Profile{L2_KIND}", duplicate=False)
    assert [(section.name, section.label, section.order_weight) for section in profile.sections] == [
        ("details", "Details", 1),
        ("builtin_profile", "Profile", -100),
        ("lacp", "LACP", 100),
        ("layer2", "Layer 2", 200),
        ("layer3", "Layer 3", 300),
    ]
    assert [section.name for section in profile.sections if section.builtin] == ["details", "builtin_profile"]
    assert profile.sections[1].collapsible is False
    assert profile.sections[1].collapsed is False
    assert {attribute.name: attribute.section for attribute in profile.attributes} == {
        "profile_name": "builtin_profile",
        "profile_priority": "builtin_profile",
        "name": "details",
        "description": "details",
        "lacp_rate": "lacp",
        "lacp_mode": "lacp",
        "l2_mode": "layer2",
        "mac_address": "layer2",
        "mtu": "layer3",
    }


@pytest.mark.parametrize("node_kind", [L2_KIND, GENERIC_KIND], ids=["node_template", "generic_template"])
def test_generated_template_shows_its_name_in_a_template_section_above_details(node_kind: str) -> None:
    schema_branch = _processed_branch_with_l2_template()

    template = schema_branch.get(name=f"Template{node_kind}", duplicate=False)
    assert [(section.name, section.label, section.order_weight) for section in template.sections] == [
        ("details", "Details", 1),
        ("builtin_template", "Template", -100),
        ("lacp", "LACP", 100),
        ("layer2", "Layer 2", 200),
        ("layer3", "Layer 3", 300),
    ]
    assert [section.name for section in template.sections if section.builtin] == ["details", "builtin_template"]
    assert template.sections[1].collapsible is False
    assert template.sections[1].collapsed is False
    assert {attribute.name: attribute.section for attribute in template.attributes} == {
        "template_name": "builtin_template",
        "name": "details",
        "description": "details",
        "lacp_rate": "lacp",
        "lacp_mode": "lacp",
        "l2_mode": "layer2",
        "mac_address": "layer2",
        "mtu": "layer3",
    }


def test_reference_to_a_declared_advanced_section_is_accepted() -> None:
    schema_branch = _processed_branch(
        schema=_lag_schema_with_unweighted_section({"name": "advanced", "label": "Advanced"})
    )

    node = schema_branch.get(name=L2_KIND, duplicate=False)
    assert node.get_attribute(name="lacp_mode").section == "advanced"
    assert [section.name for section in node.sections] == ["details", "lacp", "layer2", "layer3", "advanced"]


def test_reference_resolved_through_an_inherited_section_is_accepted() -> None:
    schema_branch = _processed_branch(schema=copy.deepcopy(LAG_SCHEMA))

    node = schema_branch.get(name=L2_KIND, duplicate=False)
    layer2 = next(section for section in node.sections if section.name == "layer2")
    assert layer2.inherited is True
    assert node.get_attribute(name="l2_mode").section == "layer2"


def test_removing_a_section_from_the_generic_refuses_its_field_on_the_next_load() -> None:
    schema_branch = _processed_branch(schema=copy.deepcopy(LAG_SCHEMA))
    generic = copy.deepcopy(LAG_SCHEMA["generics"][0])
    generic["sections"] = [{"name": "layer2", "label": "Layer 2", "state": HashableModelState.ABSENT.value}]
    next(attribute for attribute in generic["attributes"] if attribute["name"] == "mac_address")["section"] = "details"
    schema_branch.load_schema(schema=SchemaRoot(version="1.0", generics=[generic]))

    with pytest.raises(
        ValueError,
        match=exact_message(
            f"{GENERIC_KIND}.attributes.l2_mode.section: section 'layer2' is not declared on {GENERIC_KIND}"
        ),
    ):
        schema_branch.process()


def test_removing_a_generic_section_refuses_the_node_field_that_still_references_it() -> None:
    schema_branch = _processed_branch(
        schema=_lag_schema_with_l2_field(
            field_list="attributes",
            field={"name": "mtu", "kind": "Number", "optional": True, "section": "layer3"},
        )
    )
    generic = copy.deepcopy(LAG_SCHEMA["generics"][0])
    generic["sections"] = [{"name": "layer3", "label": "Layer 3", "state": HashableModelState.ABSENT.value}]
    next(attribute for attribute in generic["attributes"] if attribute["name"] == "mtu")["section"] = "details"
    schema_branch.load_schema(schema=SchemaRoot(version="1.0", generics=[generic]))

    with pytest.raises(
        ValueError,
        match=exact_message(f"{L2_KIND}.attributes.mtu.section: section 'layer3' is not declared on {L2_KIND}"),
    ):
        schema_branch.process()


def test_sections_are_collapsible_unless_declared_otherwise() -> None:
    schema_branch = _processed_branch(
        schema=_lag_schema_with_generic_sections([{"name": "summary", "label": "Summary", "collapsible": False}])
    )

    node = schema_branch.get(name=L2_KIND, duplicate=False)
    assert [(section.name, section.collapsible) for section in node.sections] == [
        ("details", False),
        ("lacp", True),
        ("layer2", True),
        ("layer3", True),
        ("summary", False),
    ]


def _reload_generic(schema_branch: SchemaBranch, generic: dict[str, Any]) -> None:
    schema_branch.load_schema(schema=SchemaRoot(version="1.0", generics=[generic]))
    schema_branch.process()


def _generic_with_field_section(field_list: str, field_name: str, section: str | None) -> dict[str, Any]:
    generic = copy.deepcopy(LAG_SCHEMA["generics"][0])
    field = next(field for field in generic[field_list] if field["name"] == field_name)
    if section is None:
        del field["section"]
    else:
        field["section"] = section
    return generic


FIELDS_IN_A_SECTION = [("attributes", "lacp_rate"), ("relationships", "sub_interfaces")]


@pytest.mark.parametrize("section", [None, "details"], ids=["section_line_removed", "section_set_to_details"])
@pytest.mark.parametrize(("field_list", "field_name"), FIELDS_IN_A_SECTION)
def test_reload_moves_a_field_back_to_details(field_list: str, field_name: str, section: str | None) -> None:
    schema_branch = _processed_branch(schema=copy.deepcopy(LAG_SCHEMA))

    _reload_generic(
        schema_branch, _generic_with_field_section(field_list=field_list, field_name=field_name, section=section)
    )

    for kind in (GENERIC_KIND, L2_KIND):
        node = schema_branch.get(name=kind, duplicate=False)
        assert next(field for field in getattr(node, field_list) if field.name == field_name).section == "details"


def test_empty_section_is_refused() -> None:
    schema = _lag_schema_with_generic_attribute_section(attribute_name="name", section="")

    with pytest.raises(
        ValueError,
        match=exact_message(f"{GENERIC_KIND}.attributes.name.section: section '' is not declared on {GENERIC_KIND}"),
    ):
        _processed_branch(schema=schema)


def test_reload_removing_a_section_and_its_references_together_is_accepted() -> None:
    schema_branch = _processed_branch(schema=copy.deepcopy(LAG_SCHEMA))
    generic = copy.deepcopy(LAG_SCHEMA["generics"][0])
    generic["sections"] = [{"name": "lacp", "label": "LACP", "state": HashableModelState.ABSENT.value}]
    for attribute in generic["attributes"]:
        if attribute.get("section") == "lacp":
            attribute["section"] = "details"

    _reload_generic(schema_branch, generic)

    node = schema_branch.get(name=L2_KIND, duplicate=False)
    assert [section.name for section in node.sections] == ["details", "layer2", "layer3"]
    assert node.get_attribute(name="lacp_rate").section == "details"
    assert node.get_attribute(name="lacp_mode").section == "details"


def test_section_marked_absent_on_a_first_load_is_dropped() -> None:
    schema = _lag_schema_with_generic_sections(
        [{"name": "legacy", "label": "Legacy", "state": HashableModelState.ABSENT.value}]
    )

    schema_branch = _processed_branch(schema=schema)

    for kind in (GENERIC_KIND, L2_KIND, "InfraLagInterfaceL3"):
        node = schema_branch.get(name=kind, duplicate=False)
        assert [section.name for section in node.sections] == ["details", "lacp", "layer2", "layer3"]


def test_reference_to_a_section_marked_absent_on_a_first_load_is_refused() -> None:
    schema = _lag_schema_with_generic_sections(
        [{"name": "legacy", "label": "Legacy", "state": HashableModelState.ABSENT.value}]
    )
    lacp_rate = next(attribute for attribute in schema["generics"][0]["attributes"] if attribute["name"] == "lacp_rate")
    lacp_rate["section"] = "legacy"

    with pytest.raises(
        ValueError,
        match=exact_message(
            f"{GENERIC_KIND}.attributes.lacp_rate.section: section 'legacy' is not declared on {GENERIC_KIND}"
        ),
    ):
        _processed_branch(schema=schema)


def test_emptying_inherit_from_drops_the_inherited_sections() -> None:
    generic = {
        "name": "Item",
        "namespace": "Test",
        "sections": [{"name": "spare", "label": "Spare"}],
        "attributes": [{"name": "name", "kind": "Text"}],
    }
    node = {
        "name": "Thing",
        "namespace": "Test",
        "inherit_from": ["TestItem"],
        "sections": [{"name": "extra", "label": "Extra"}],
    }
    schema_branch = _processed_branch(schema={"version": "1.0", "generics": [generic], "nodes": [node]})

    schema_branch.load_schema(schema=SchemaRoot(version="1.0", nodes=[{**node, "inherit_from": []}]))
    schema_branch.process()

    sections = schema_branch.get(name="TestThing", duplicate=False).sections
    assert [(section.name, section.inherited) for section in sections] == [("details", False), ("extra", False)]


def test_removing_the_generic_keeps_the_sections_its_remaining_fields_reference() -> None:
    schema_branch = SchemaBranch(cache={}, name="main")
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    schema_branch.load_schema(schema=SchemaRoot(**copy.deepcopy(LAG_SCHEMA)))
    schema_branch.process()

    l2 = {**copy.deepcopy(LAG_SCHEMA["nodes"][L2_INDEX]), "inherit_from": []}
    schema_branch.load_schema(schema=SchemaRoot(version="1.0", nodes=[l2]))
    schema_branch.process()

    node = schema_branch.get(name=L2_KIND, duplicate=False)
    profile = schema_branch.get(name=f"Profile{L2_KIND}", duplicate=False)
    assert [(section.name, section.inherited) for section in node.sections] == [
        ("details", False),
        ("lacp", True),
        ("layer2", True),
        ("layer3", True),
    ]
    assert profile.get_attribute(name="lacp_rate").section == "lacp"
    assert "lacp" in {section.name for section in profile.sections}


def test_reload_changing_only_the_section_order_changes_the_hash_and_the_diff() -> None:
    reordered = copy.deepcopy(LAG_SCHEMA)
    reordered["generics"][0]["sections"] = [
        {**section, "order_weight": None} for section in reversed(reordered["generics"][0]["sections"])
    ]
    original = copy.deepcopy(LAG_SCHEMA)
    original["generics"][0]["sections"] = [
        {**section, "order_weight": None} for section in original["generics"][0]["sections"]
    ]
    schema_branch = _processed_branch(schema=original)
    before = schema_branch.get_generic(name=GENERIC_KIND, duplicate=True)
    schema_branch.load_schema(schema=SchemaRoot(version="1.0", generics=reordered["generics"]))
    schema_branch.process()
    after = schema_branch.get_generic(name=GENERIC_KIND, duplicate=False)

    assert [section.name for section in after.sections] == ["details", "layer3", "layer2", "lacp"]
    assert after.get_hash() != before.get_hash()
    assert "sections" in before.diff(other=after).changed


def test_branches_compare_sections_in_order() -> None:
    sections = next(attribute for attribute in base_node_schema.attributes if attribute.name == "sections")

    assert sections.ordered is True


@pytest.mark.parametrize(
    "kind",
    [GENERIC_KIND, L2_KIND, f"Profile{L2_KIND}", f"Template{L2_KIND}", f"Template{GENERIC_KIND}"],
)
def test_every_kind_lists_the_builtin_details_section_first(kind: str) -> None:
    schema_branch = _processed_branch_with_l2_template()

    details = schema_branch.get(name=kind, duplicate=False).sections[0]

    assert details.model_dump(include={"name", "label", "order_weight", "collapsible", "collapsed", "builtin"}) == {
        "name": "details",
        "label": "Details",
        "order_weight": 1,
        "collapsible": False,
        "collapsed": False,
        "builtin": True,
    }


def test_processing_again_keeps_a_single_details_section() -> None:
    schema_branch = _processed_branch(schema=copy.deepcopy(LAG_SCHEMA))
    before = schema_branch.get_hash()

    schema_branch.load_schema(schema=SchemaRoot(**copy.deepcopy(LAG_SCHEMA)))
    schema_branch.process()

    assert schema_branch.get_hash() == before
    assert [section.name for section in schema_branch.get(name=L2_KIND, duplicate=False).sections].count("details") == 1


def test_diff_leaves_out_the_builtin_details_section() -> None:
    generic = _processed_branch(schema=copy.deepcopy(LAG_SCHEMA)).get_generic(name=GENERIC_KIND, duplicate=True)
    without_details = generic.model_copy(update={"sections": generic.local_sections})

    assert "sections" not in generic.diff(other=without_details).changed
