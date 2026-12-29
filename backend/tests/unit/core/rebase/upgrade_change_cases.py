"""The changes of a schema that a user can make before an upgrade or after it, each as the schema files that make it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.schema import NodeSchema, RelationshipSchema
from infrahub.core.schema_change.enums import SchemaOperationSection
from infrahub.core.schema_change.schema_elements import find_element
from tests.unit.core.rebase.upgrade_changes import CHOICES, DEVICE, TEXT, WITHOUT_PROFILE, LoadRefusedError

if TYPE_CHECKING:
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.schema.schema_branch import SchemaBranch
    from tests.unit.core.rebase.upgrade_changes import Load, SchemaFile

ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
RELATIONSHIPS = SchemaOperationSection.RELATIONSHIPS
TEXT_AREA: dict[str, Any] = {"kind": "TextArea", "optional": True}
TO_TAGS: dict[str, Any] = {"peer": "TestingTag", "cardinality": "many", "optional": True}
RENAMED_DEVICE = "TestingRouter"
GENERICS = frozenset({"TestingAsset", "TestingOwned", "TestingTracked"})


@dataclass(frozen=True)
class SchemaChangeCase:
    name: str
    loads: tuple[Load, ...]
    """One load for each schema file, in order."""


def _file(kind: str, /, **fields: Any) -> SchemaFile:
    definition = {"name": kind.removeprefix("Testing"), "namespace": "Testing", **WITHOUT_PROFILE, **fields}
    return {"generics" if kind in GENERICS else "nodes": [definition]}


def _find_kind(schema: SchemaBranch, kind: str) -> MainSchemaTypes:
    """Return a kind of the schema, and the renamed device when `kind` is the device and a load renamed it.

    Raises:
        LoadRefusedError: When the schema does not have the kind.

    """
    for name in (kind, RENAMED_DEVICE) if kind == DEVICE else (kind,):
        if schema.has(name=name):
            return schema.get(name=name, duplicate=False)
    raise LoadRefusedError(f"The schema has no {kind}")


def _change_file(node: MainSchemaTypes, /, **changes: Any) -> SchemaFile:
    """Return a file that states a kind by its ID and its name, with its current generics, and these changes."""
    inherited = {"inherit_from": node.inherit_from} if isinstance(node, NodeSchema) else {}
    return _file(node.kind, **{"id": node.id, **inherited, **changes})


def state_element(section: SchemaOperationSection, name: str, definition: dict[str, Any], kind: str = DEVICE) -> Load:
    """Return a load that adds an element, or gives it the values of the definition when the kind has it."""
    return lambda schema: _change_file(
        _find_kind(schema=schema, kind=kind), **{section.value: [{"name": name, **definition}]}
    )


def change_element(section: SchemaOperationSection, name: str, kind: str = DEVICE, /, **changes: Any) -> Load:
    """Return a load that changes an element, which it names by its ID and its name."""

    def load(schema: SchemaBranch) -> SchemaFile:
        node = _find_kind(schema=schema, kind=kind)
        element = find_element(node=node, section=section, name=name)
        if element is None:
            raise LoadRefusedError(f"{node.kind} has no {name}")
        stated: dict[str, Any] = {"id": element.id, "name": name, "kind": element.kind, "optional": True}
        if isinstance(element, RelationshipSchema):
            stated |= {"peer": element.peer, "cardinality": element.cardinality, "identifier": element.identifier}
        elif element.choices is not None:
            stated["choices"] = [{"name": choice.name} for choice in element.choices]
        return _change_file(node, **{section.value: [{**stated, **changes}]})

    return load


def _change_kind(kind: str, /, **changes: Any) -> Load:
    """Return a load that changes a kind, which it names by its ID and its name."""

    def load(schema: SchemaBranch) -> SchemaFile:
        node = _find_kind(schema=schema, kind=kind)
        if "name" in changes and schema.has(name=f"Testing{changes['name']}"):
            raise LoadRefusedError(f"The schema has Testing{changes['name']}")
        return _change_file(node, **changes)

    return load


def _add_kind(kind: str, /, **fields: Any) -> Load:
    def load(schema: SchemaBranch) -> SchemaFile:
        if schema.has(name=kind):
            raise LoadRefusedError(f"The schema has {kind}")
        return _file(kind, attributes=[{"name": "name", "kind": "Text"}], **fields)

    return load


def _rename_the_peer_of_the_relationships(schema: SchemaBranch) -> SchemaFile:
    renamed = _change_kind("TestingTag", name="Label")(schema)
    device = _find_kind(schema=schema, kind=DEVICE)
    peers = [
        {
            "id": relationship.id,
            "name": relationship.name,
            "peer": "TestingLabel",
            "cardinality": "many",
            "optional": True,
            "identifier": relationship.identifier,
        }
        for relationship in device.relationships
        if relationship.peer == "TestingTag"
    ]
    return {"nodes": [*renamed["nodes"], *_change_file(device, relationships=peers)["nodes"]]}


def _element_cases(
    section: SchemaOperationSection, first: str, second: str, definition: dict[str, Any], changed: dict[str, Any]
) -> list[SchemaChangeCase]:
    """Return the changes of two elements that the base schema has, and of elements with the names `added`, `renamed` and `again`.

    Args:
        definition: What an added element holds beside its name.
        changed: Another value of a property that a migration or a validation follows.

    """
    noun = section.value.removesuffix("s")
    prefix = noun[:3]
    added, renamed, again = f"{prefix}_added", f"{prefix}_renamed", f"{prefix}_renamed_again"

    def add(name: str) -> Load:
        extra = {} if section is ATTRIBUTES else {"identifier": f"device__{name}"}
        return state_element(section, name, {**definition, **extra})

    def remove(name: str) -> Load:
        return change_element(section, name, state="absent")

    def rename(name: str, new_name: str) -> Load:
        return change_element(section, name, name=new_name)

    def label(name: str) -> Load:
        return change_element(section, name, label="Another label")

    def change(name: str) -> Load:
        return change_element(section, name, **changed)

    loads: dict[str, tuple[Load, ...]] = {
        "add": (add(added),),
        "remove": (remove(first),),
        "rename": (rename(first, renamed),),
        "change_property": (change(first),),
        "change_label": (label(first),),
        "add_then_remove": (add(added), remove(added)),
        "add_then_rename": (add(added), rename(added, renamed)),
        "add_then_change_property": (add(added), change(added)),
        "rename_twice": (rename(first, renamed), rename(renamed, again)),
        "rename_and_back": (rename(first, renamed), rename(renamed, first)),
        "rename_then_change_property": (rename(first, renamed), change(renamed)),
        "rename_then_remove": (rename(first, renamed), remove(renamed)),
        "remove_then_add_again": (remove(first), add(first)),
        "rename_then_add_the_freed_name": (rename(first, renamed), add(first)),
        "remove_then_rename_another_to_the_freed_name": (remove(first), rename(second, first)),
        "rename_then_rename_another_to_the_freed_name": (rename(first, renamed), rename(second, first)),
        "exchange_two_names": (rename(first, renamed), rename(second, first), rename(renamed, second)),
        "remove_the_added": (remove(added),),
        "rename_the_added": (rename(added, again),),
        "change_property_of_the_added": (change(added),),
        "add_the_freed_name": (add(first),),
        "rename_another_to_the_freed_name": (rename(second, first),),
        "rename_the_added_to_the_freed_name": (rename(added, first),),
        "remove_the_renamed": (remove(renamed),),
        "rename_the_renamed": (rename(renamed, again),),
        "rename_the_renamed_back": (rename(renamed, first),),
        "change_property_of_the_renamed": (change(renamed),),
    }
    return [SchemaChangeCase(name=f"{noun}_{name}", loads=element_loads) for name, element_loads in loads.items()]


_KIND_LOADS: dict[str, tuple[Load, ...]] = {
    "add": (_add_kind("TestingRack"),),
    "remove": (_change_kind("TestingCrate", state="absent"),),
    "rename": (_change_kind("TestingCrate", name="Box"),),
    "rename_a_peer": (_rename_the_peer_of_the_relationships,),
    "rename_the_device": (_change_kind(DEVICE, name="Router"),),
    "change_label": (_change_kind("TestingCrate", label="Another label"),),
    "add_then_remove": (_add_kind("TestingRack"), _change_kind("TestingRack", state="absent")),
    "add_then_rename": (_add_kind("TestingRack"), _change_kind("TestingRack", name="Box")),
    "rename_twice": (_change_kind("TestingCrate", name="Box"), _change_kind("TestingBox", name="Bin")),
    "rename_and_back": (_change_kind("TestingCrate", name="Box"), _change_kind("TestingBox", name="Crate")),
    "rename_then_change_label": (
        _change_kind("TestingCrate", name="Box"),
        _change_kind("TestingBox", label="Another label"),
    ),
    "rename_then_remove": (_change_kind("TestingCrate", name="Box"), _change_kind("TestingBox", state="absent")),
    "remove_then_add_again": (_change_kind("TestingCrate", state="absent"), _add_kind("TestingCrate")),
    "rename_then_add_the_freed_name": (_change_kind("TestingCrate", name="Box"), _add_kind("TestingCrate")),
    "remove_then_rename_another_to_the_freed_name": (
        _change_kind("TestingCrate", state="absent"),
        _change_kind("TestingPallet", name="Crate"),
    ),
    "exchange_two_names": (
        _change_kind("TestingCrate", name="Box"),
        _change_kind("TestingPallet", name="Crate"),
        _change_kind("TestingBox", name="Pallet"),
    ),
    "remove_the_added": (_change_kind("TestingRack", state="absent"),),
    "rename_the_added": (_change_kind("TestingRack", name="Bin"),),
    "change_label_of_the_added": (_change_kind("TestingRack", label="Another label"),),
    "add_the_freed_name": (_add_kind("TestingCrate"),),
    "rename_another_to_the_freed_name": (_change_kind("TestingPallet", name="Crate"),),
    "remove_the_renamed": (_change_kind("TestingBox", state="absent"),),
    "rename_the_renamed": (_change_kind("TestingBox", name="Bin"),),
    "rename_the_renamed_back": (_change_kind("TestingBox", name="Crate"),),
    "change_label_of_the_renamed": (_change_kind("TestingBox", label="Another label"),),
    "add_an_attribute": (state_element(ATTRIBUTES, "depth", TEXT, "TestingCrate"),),
    "add_an_attribute_to_the_renamed": (state_element(ATTRIBUTES, "depth", TEXT, "TestingBox"),),
}

_ADD_TRACKED = _add_kind("TestingTracked")
_INHERITANCE_LOADS: dict[str, tuple[Load, ...]] = {
    "add": (_change_kind(DEVICE, inherit_from=["TestingAsset", "TestingOwned"]),),
    "remove": (_change_kind(DEVICE, inherit_from=[]),),
    "replace": (_change_kind(DEVICE, inherit_from=["TestingOwned"]),),
    "add_then_remove": (
        _change_kind(DEVICE, inherit_from=["TestingAsset", "TestingOwned"]),
        _change_kind(DEVICE, inherit_from=["TestingAsset"]),
    ),
    "restore": (_change_kind(DEVICE, inherit_from=["TestingAsset"]),),
    "of_an_added_generic": (
        _ADD_TRACKED,
        _change_kind(DEVICE, inherit_from=["TestingAsset", "TestingTracked"]),
    ),
    "add_attribute_to_the_generic": (state_element(ATTRIBUTES, "warranty", TEXT, "TestingAsset"),),
    "remove_attribute_of_the_generic": (change_element(ATTRIBUTES, "serial", "TestingAsset", state="absent"),),
    "rename_attribute_of_the_generic": (change_element(ATTRIBUTES, "serial", "TestingAsset", name="serial_number"),),
    "rename_attribute_of_the_generic_back": (
        change_element(ATTRIBUTES, "serial_number", "TestingAsset", name="serial"),
    ),
    "change_label_of_the_inherited_attribute": (change_element(ATTRIBUTES, "serial", "TestingAsset", label="Number"),),
    "define_an_inherited_attribute_on_the_kind": (state_element(ATTRIBUTES, "serial", {**TEXT, "label": "Own"}),),
    "rename_attribute_of_the_generic_then_rename_another_to_the_freed_name": (
        change_element(ATTRIBUTES, "serial", "TestingAsset", name="serial_number"),
        change_element(ATTRIBUTES, "color", name="serial"),
    ),
    "rename_then_rename_attribute_of_the_generic_to_the_freed_name": (
        change_element(ATTRIBUTES, "color", name="paint"),
        change_element(ATTRIBUTES, "serial", "TestingAsset", name="color"),
    ),
    "remove_then_rename_attribute_of_the_generic_to_the_freed_name": (
        change_element(ATTRIBUTES, "color", state="absent"),
        change_element(ATTRIBUTES, "serial", "TestingAsset", name="color"),
    ),
}

_NAME_BETWEEN_SECTIONS_LOADS: dict[str, tuple[Load, ...]] = {
    "remove_attribute_then_rename_relationship_to_the_freed_name": (
        change_element(ATTRIBUTES, "finish", state="absent"),
        change_element(RELATIONSHIPS, "spares", name="finish"),
    ),
    "remove_relationship_then_rename_attribute_to_the_freed_name": (
        change_element(RELATIONSHIPS, "spares", state="absent"),
        change_element(ATTRIBUTES, "finish", name="spares"),
    ),
    "rename_attribute_then_rename_relationship_to_the_freed_name": (
        change_element(ATTRIBUTES, "finish", name="coating"),
        change_element(RELATIONSHIPS, "spares", name="finish"),
    ),
}

_DROPDOWN_LOADS: dict[str, tuple[Load, ...]] = {
    "add_choice": (change_element(ATTRIBUTES, "status", choices=[*CHOICES, {"name": "retired"}]),),
    "remove_choice": (
        change_element(ATTRIBUTES, "status", choices=[CHOICES[0], {"name": "reserved", "state": "absent"}]),
    ),
    "add_then_remove_choice": (
        change_element(ATTRIBUTES, "status", choices=[*CHOICES, {"name": "retired"}]),
        change_element(ATTRIBUTES, "status", choices=[*CHOICES, {"name": "retired", "state": "absent"}]),
    ),
    "change_choice": (change_element(ATTRIBUTES, "status", choices=[{"name": "active", "color": "#2e7d32"}]),),
    "remove_the_added_choice": (
        change_element(ATTRIBUTES, "status", choices=[*CHOICES, {"name": "retired", "state": "absent"}]),
    ),
}

NO_CHANGE = SchemaChangeCase(name="no_change", loads=())
RENAME_THE_DEVICE = SchemaChangeCase(name="kind_rename_the_device", loads=_KIND_LOADS["rename_the_device"])
RENAME_FINISH_TO_COATING = SchemaChangeCase(
    name="attribute_rename_finish_to_coating", loads=(change_element(ATTRIBUTES, "finish", name="coating"),)
)
ADD_SIZE = SchemaChangeCase(name="attribute_add_size", loads=(state_element(ATTRIBUTES, "size", TEXT),))

ATTRIBUTE_CASES = _element_cases(ATTRIBUTES, "color", "finish", definition=TEXT, changed=TEXT_AREA)
RELATIONSHIP_CASES = _element_cases(
    RELATIONSHIPS, "tags", "spares", definition=TO_TAGS, changed={"optional": True, "max_count": 5}
)
KIND_CASES = [SchemaChangeCase(name=f"kind_{name}", loads=loads) for name, loads in _KIND_LOADS.items()]
INHERITANCE_CASES = [
    SchemaChangeCase(name=f"inheritance_{name}", loads=loads) for name, loads in _INHERITANCE_LOADS.items()
]
DROPDOWN_CASES = [SchemaChangeCase(name=f"dropdown_{name}", loads=loads) for name, loads in _DROPDOWN_LOADS.items()]
NAME_BETWEEN_SECTIONS_CASES = [
    SchemaChangeCase(name=f"name_between_sections_{name}", loads=loads)
    for name, loads in _NAME_BETWEEN_SECTIONS_LOADS.items()
]

SCHEMA_CHANGE_CASES = [
    NO_CHANGE,
    *ATTRIBUTE_CASES,
    *RELATIONSHIP_CASES,
    *KIND_CASES,
    *INHERITANCE_CASES,
    *DROPDOWN_CASES,
    *NAME_BETWEEN_SECTIONS_CASES,
]
