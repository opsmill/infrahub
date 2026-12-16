from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.api.schema import SchemaLoadAPI
from infrahub.core.constants import RESTRICTED_NAMESPACES
from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.schema.cleared_fields import SchemaFieldClearsReader
from infrahub.core.schema.renames.file_checker import SchemaRenameFileChecker
from infrahub.core.schema.schema_branch import SchemaBranch


def _empty_branch_schema() -> SchemaBranch:
    return SchemaBranch(cache={}, name="main")


def _branch_schema_with_endpoint_generic(*, generic: bool = True) -> SchemaBranch:
    """Return a branch with `DcimDevice`, which inherits `hostname` and `site`, and optionally its generic."""
    schema_branch = SchemaBranch(cache={}, name="main")
    generics = [
        GenericSchema(
            id="stored-endpoint",
            name="Endpoint",
            namespace="Infra",
            attributes=[AttributeSchema(name="hostname", kind="Text")],
            relationships=[RelationshipSchema(name="site", peer="InfraSite")],
        )
    ]
    device = NodeSchema(
        id="stored-device",
        name="Device",
        namespace="Dcim",
        inherit_from=["InfraEndpoint"],
        attributes=[AttributeSchema(name="hostname", kind="Text", inherited=True)],
        relationships=[RelationshipSchema(name="site", peer="InfraSite", inherited=True)],
    )
    schema_branch.load_schema(schema=SchemaRoot(generics=generics if generic else [], nodes=[device]))
    return schema_branch


def _check(*payloads: dict[str, Any], branch_schema: SchemaBranch | None = None) -> list[str]:
    loaded = [SchemaLoadAPI.model_validate(payload) for payload in payloads]
    return SchemaRenameFileChecker().check(
        branch_schema=branch_schema or _empty_branch_schema(),
        schemas=[schema.internal_schema for schema in loaded],
        file_clears=SchemaFieldClearsReader().read_files(payloads=[schema.payload for schema in loaded]),
    )


def _node(
    name: str = "Device",
    namespace: str = "Dcim",
    attributes: list[dict[str, Any]] | None = None,
    relationships: list[dict[str, Any]] | None = None,
    **node_fields: Any,
) -> dict[str, Any]:
    return {
        "name": name,
        "namespace": namespace,
        "attributes": attributes if attributes is not None else [{"name": "serial", "kind": "Text"}],
        "relationships": relationships or [],
        **node_fields,
    }


def _generic(
    name: str = "Endpoint",
    namespace: str = "Infra",
    attributes: list[dict[str, Any]] | None = None,
    relationships: list[dict[str, Any]] | None = None,
    **generic_fields: Any,
) -> dict[str, Any]:
    return {
        "name": name,
        "namespace": namespace,
        "attributes": attributes if attributes is not None else [{"name": "hostname", "kind": "Text"}],
        "relationships": relationships or [],
        **generic_fields,
    }


def _file(
    nodes: list[dict[str, Any]] | None = None,
    generics: list[dict[str, Any]] | None = None,
    extensions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"version": "1.0", "nodes": nodes or [], "generics": generics or []}
    if extensions is not None:
        payload["extensions"] = {"nodes": extensions}
    return payload


def _attribute(name: str = "hostname", **fields: Any) -> dict[str, Any]:
    return {"name": name, "kind": "Text", **fields}


def _relationship(name: str = "site", **fields: Any) -> dict[str, Any]:
    return {"name": name, "peer": "InfraSite", **fields}


def test_id_and_migrate_on_one_element_are_refused_when_the_id_is_not_on_the_branch() -> None:
    errors = _check(_file(nodes=[_node(id="id-from-another-instance", migrate=[{"namespace": "Infra"}])]))

    assert errors == ["DcimDevice: 'id' and 'migrate' are both set, remove 'id'"]


@pytest.mark.parametrize("migrate", [pytest.param(None, id="null"), pytest.param([], id="empty_list")])
def test_id_with_an_empty_migrate_is_accepted(migrate: list[Any] | None) -> None:
    errors = _check(
        _file(
            nodes=[
                _node(
                    id="stored-device",
                    migrate=migrate,
                    attributes=[_attribute(id="stored-hostname", migrate=migrate)],
                    relationships=[_relationship(id="stored-site", migrate=migrate)],
                )
            ]
        )
    )

    assert errors == []


@dataclass(frozen=True)
class EmptyEntryCase:
    name: str
    file: dict[str, Any]
    expected: list[str]


@pytest.mark.parametrize(
    "test_case",
    [
        EmptyEntryCase(
            name="node",
            file=_file(nodes=[_node(migrate=[{}])]),
            expected=["DcimDevice: a 'migrate' entry needs 'name' or 'namespace'"],
        ),
        EmptyEntryCase(
            name="generic",
            file=_file(generics=[_generic(migrate=[{}])]),
            expected=["InfraEndpoint: a 'migrate' entry needs 'name' or 'namespace'"],
        ),
    ],
    ids=lambda test_case: test_case.name,
)
def test_entry_with_neither_name_nor_namespace_is_refused(test_case: EmptyEntryCase) -> None:
    assert _check(test_case.file) == test_case.expected


@pytest.mark.parametrize(
    "test_case",
    [
        EmptyEntryCase(
            name="node_entry_with_the_same_namespace",
            file=_file(nodes=[_node(migrate=[{"namespace": "Dcim"}])]),
            expected=["DcimDevice: 'migrate' lists the element's own name 'DcimDevice', remove the entry"],
        ),
        EmptyEntryCase(
            name="generic_entry_with_the_same_name",
            file=_file(generics=[_generic(migrate=[{"name": "Endpoint"}])]),
            expected=["InfraEndpoint: 'migrate' lists the element's own name 'InfraEndpoint', remove the entry"],
        ),
        EmptyEntryCase(
            name="attribute",
            file=_file(nodes=[_node(attributes=[_attribute(migrate=[{"name": "hostname"}])])]),
            expected=["DcimDevice.hostname: 'migrate' lists the element's own name 'hostname', remove the entry"],
        ),
        EmptyEntryCase(
            name="relationship",
            file=_file(nodes=[_node(relationships=[_relationship(migrate=[{"name": "site"}])])]),
            expected=["DcimDevice.site: 'migrate' lists the element's own name 'site', remove the entry"],
        ),
    ],
    ids=lambda test_case: test_case.name,
)
def test_entry_equal_to_the_own_new_name_is_refused(test_case: EmptyEntryCase) -> None:
    assert _check(test_case.file) == test_case.expected


@pytest.mark.parametrize("namespace", RESTRICTED_NAMESPACES)
def test_entry_naming_a_restricted_namespace_is_refused(namespace: str) -> None:
    errors = _check(_file(nodes=[_node(migrate=[{"namespace": namespace}])]))

    assert errors == [f"DcimDevice: 'migrate' cannot name the restricted namespace '{namespace}', remove the entry"]


def test_same_previous_kind_listed_by_two_nodes_is_refused() -> None:
    errors = _check(
        _file(
            nodes=[
                _node(name="Device", migrate=[{"namespace": "Infra", "name": "Device"}]),
                _node(name="Router", migrate=[{"namespace": "Infra", "name": "Device"}]),
            ]
        )
    )

    assert errors == [
        "DcimRouter: 'InfraDevice' is also listed in 'migrate' of 'DcimDevice', remove it from one of the lists"
    ]


def test_same_previous_field_name_listed_by_two_attributes_of_one_node_is_refused() -> None:
    errors = _check(
        _file(
            nodes=[
                _node(
                    attributes=[
                        _attribute(name="hostname", migrate=[{"name": "name"}]),
                        _attribute(name="label", migrate=[{"name": "name"}]),
                    ]
                )
            ]
        )
    )

    assert errors == [
        "DcimDevice.label: 'name' is also listed in 'migrate' of 'DcimDevice.hostname', remove it from one of the lists"
    ]


def test_kind_reused_while_listed_is_refused() -> None:
    errors = _check(
        _file(nodes=[_node(name="Device", migrate=[{"name": "Router"}]), _node(name="Router")]),
    )

    assert errors == [
        "DcimRouter: 'DcimRouter' is listed in 'migrate' of 'DcimDevice', "
        "remove it from 'migrate' before reusing the name"
    ]


def test_field_name_reused_in_the_same_node_while_listed_is_refused() -> None:
    errors = _check(
        _file(
            nodes=[_node(attributes=[_attribute(name="hostname", migrate=[{"name": "name"}]), _attribute(name="name")])]
        )
    )

    assert errors == [
        "DcimDevice.name: 'name' is listed in 'migrate' of 'DcimDevice.hostname', "
        "remove it from 'migrate' before reusing the name"
    ]


@dataclass
class ListedAndAbsentCase:
    name: str
    file: dict[str, Any]
    expected_error: str


LISTED_AND_ABSENT_CASES: list[ListedAndAbsentCase] = [
    ListedAndAbsentCase(
        name="node",
        file=_file(
            nodes=[_node(name="Device", migrate=[{"namespace": "Infra"}]), _node(namespace="Infra", state="absent")]
        ),
        expected_error=(
            "InfraDevice: 'InfraDevice' is listed in 'migrate' of 'DcimDevice' and has 'state: absent', "
            "remove one of them"
        ),
    ),
    ListedAndAbsentCase(
        name="generic",
        file=_file(generics=[_generic(namespace="Dcim", migrate=[{"namespace": "Infra"}]), _generic(state="absent")]),
        expected_error=(
            "InfraEndpoint: 'InfraEndpoint' is listed in 'migrate' of 'DcimEndpoint' and has 'state: absent', "
            "remove one of them"
        ),
    ),
    ListedAndAbsentCase(
        name="attribute",
        file=_file(
            nodes=[
                _node(
                    attributes=[
                        _attribute(name="hostname", migrate=[{"name": "name"}]),
                        _attribute(name="name", state="absent"),
                    ]
                )
            ]
        ),
        expected_error=(
            "DcimDevice.name: 'name' is listed in 'migrate' of 'DcimDevice.hostname' and has 'state: absent', "
            "remove one of them"
        ),
    ),
    ListedAndAbsentCase(
        name="relationship",
        file=_file(
            nodes=[
                _node(
                    relationships=[
                        _relationship(name="site", migrate=[{"name": "location"}]),
                        _relationship(name="location", state="absent"),
                    ]
                )
            ]
        ),
        expected_error=(
            "DcimDevice.location: 'location' is listed in 'migrate' of 'DcimDevice.site' and has 'state: absent', "
            "remove one of them"
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in LISTED_AND_ABSENT_CASES])
def test_previous_name_marked_absent_in_the_same_load_is_refused(test_case: ListedAndAbsentCase) -> None:
    assert _check(test_case.file) == [test_case.expected_error]


def test_previous_name_marked_absent_in_another_file_of_the_load_is_refused() -> None:
    errors = _check(
        _file(nodes=[_node(name="Device", migrate=[{"namespace": "Infra"}])]),
        _file(nodes=[_node(namespace="Infra", state="absent")]),
    )

    assert errors == [
        "InfraDevice: 'InfraDevice' is listed in 'migrate' of 'DcimDevice' and has 'state: absent', remove one of them"
    ]


@dataclass(frozen=True)
class InheritedFieldCase:
    name: str
    field: dict[str, Any]
    generic_in_files: bool
    expected: list[str]


def _inherited_cases(field_name: str, build: Any) -> list[InheritedFieldCase]:
    expected = [
        f"DcimDevice.{field_name}: '{field_name}' is inherited from 'InfraEndpoint', set 'migrate' on the generic"
    ]
    return [
        InheritedFieldCase(
            name=f"{field_name}_list_generic_in_files",
            field=build(migrate=[{"name": "previous"}]),
            generic_in_files=True,
            expected=expected,
        ),
        InheritedFieldCase(
            name=f"{field_name}_null_generic_in_files",
            field=build(migrate=None),
            generic_in_files=True,
            expected=[],
        ),
        InheritedFieldCase(
            name=f"{field_name}_empty_list_generic_in_files",
            field=build(migrate=[]),
            generic_in_files=True,
            expected=[],
        ),
        InheritedFieldCase(
            name=f"{field_name}_list_generic_on_the_branch_only",
            field=build(migrate=[{"name": "previous"}]),
            generic_in_files=False,
            expected=expected,
        ),
    ]


@pytest.mark.parametrize(
    "test_case",
    [
        *_inherited_cases("hostname", lambda **fields: _attribute(name="hostname", **fields)),
        *_inherited_cases("site", lambda **fields: _relationship(name="site", **fields)),
    ],
    ids=lambda test_case: test_case.name,
)
def test_migrate_with_entries_on_an_inherited_field_at_node_level_is_refused(test_case: InheritedFieldCase) -> None:
    is_attribute = "kind" in test_case.field
    node = _node(
        inherit_from=["InfraEndpoint"],
        attributes=[test_case.field] if is_attribute else [],
        relationships=[] if is_attribute else [test_case.field],
    )
    generics = [_generic(relationships=[_relationship(name="site")])] if test_case.generic_in_files else []

    errors = _check(
        _file(nodes=[node], generics=generics),
        branch_schema=_branch_schema_with_endpoint_generic(generic=not test_case.generic_in_files),
    )

    assert errors == test_case.expected


@pytest.mark.parametrize(
    "test_case",
    [
        EmptyEntryCase(
            name="node_with_a_list",
            file=_file(nodes=[_node(state="absent", migrate=[{"namespace": "Infra"}])]),
            expected=["DcimDevice: 'migrate' cannot be set on an element marked absent, remove 'migrate'"],
        ),
        EmptyEntryCase(
            name="attribute_with_a_list",
            file=_file(nodes=[_node(attributes=[_attribute(state="absent", migrate=[{"name": "name"}])])]),
            expected=["DcimDevice.hostname: 'migrate' cannot be set on an element marked absent, remove 'migrate'"],
        ),
        EmptyEntryCase(
            name="relationship_with_a_list",
            file=_file(nodes=[_node(relationships=[_relationship(state="absent", migrate=[{"name": "location"}])])]),
            expected=["DcimDevice.site: 'migrate' cannot be set on an element marked absent, remove 'migrate'"],
        ),
    ],
    ids=lambda test_case: test_case.name,
)
def test_migrate_on_an_element_marked_absent_is_refused(test_case: EmptyEntryCase) -> None:
    assert _check(test_case.file) == test_case.expected


@pytest.mark.parametrize(
    "file",
    [
        pytest.param(_file(nodes=[_node(state="absent", migrate=None)]), id="node"),
        pytest.param(_file(nodes=[_node(attributes=[_attribute(state="absent", migrate=None)])]), id="attribute"),
        pytest.param(_file(nodes=[_node(state="absent", migrate=[])]), id="node_with_an_empty_list"),
        pytest.param(
            _file(nodes=[_node(attributes=[_attribute(state="absent", migrate=[])])]), id="attribute_with_an_empty_list"
        ),
    ],
)
def test_null_or_empty_migrate_on_an_element_marked_absent_is_accepted(file: dict[str, Any]) -> None:
    assert _check(file) == []


@dataclass(frozen=True)
class TwoFilesCase:
    name: str
    first: list[dict[str, str]] | None
    second: list[dict[str, str]] | None


DIFFERENT_LIST_CASES = [
    TwoFilesCase(name="different_entries", first=[{"name": "name"}], second=[{"name": "label"}]),
    TwoFilesCase(name="empty_list_and_a_list", first=[], second=[{"name": "name"}]),
    TwoFilesCase(name="null_and_a_list", first=None, second=[{"name": "name"}]),
]


def _attribute_migrate_file(migrate: Any) -> dict[str, Any]:
    return _file(nodes=[_node(attributes=[_attribute(migrate=migrate)])])


@pytest.mark.parametrize("test_case", DIFFERENT_LIST_CASES, ids=lambda test_case: test_case.name)
def test_two_files_with_different_migrate_lists_are_refused(test_case: TwoFilesCase) -> None:
    errors = _check(_attribute_migrate_file(test_case.first), _attribute_migrate_file(test_case.second))

    assert errors == ["DcimDevice.hostname: the files give different 'migrate' lists, give the same list in every file"]


def test_two_files_with_different_migrate_lists_on_a_node_are_refused() -> None:
    errors = _check(
        _file(nodes=[_node(migrate=[{"namespace": "Infra"}])]),
        _file(nodes=[_node(migrate=[{"namespace": "Network"}])]),
    )

    assert errors == ["DcimDevice: the files give different 'migrate' lists, give the same list in every file"]


@pytest.mark.parametrize(
    "file",
    [
        pytest.param(
            _file(extensions=[{"kind": "DcimDevice", "attributes": [_attribute(migrate=[{"name": "name"}])]}]),
            id="attribute_with_a_list",
        ),
        pytest.param(
            _file(extensions=[{"kind": "DcimDevice", "attributes": [_attribute(migrate=None)]}]),
            id="attribute_with_null",
        ),
        pytest.param(
            _file(extensions=[{"kind": "DcimDevice", "relationships": [_relationship(migrate=[])]}]),
            id="relationship_with_an_empty_list",
        ),
    ],
)
def test_migrate_on_a_field_of_an_extension_is_refused(file: dict[str, Any]) -> None:
    errors = _check(file)

    field_name = (file["extensions"]["nodes"][0].get("attributes") or file["extensions"]["nodes"][0]["relationships"])[
        0
    ]["name"]
    assert errors == [
        f"DcimDevice.{field_name}: 'migrate' is not accepted in 'extensions', set it on the node or generic definition"
    ]


@dataclass(frozen=True)
class ExtensionOfDefinedNodeCase:
    name: str
    node: dict[str, Any]
    extension: dict[str, Any]
    expected: list[str]


@pytest.mark.parametrize(
    "test_case",
    [
        ExtensionOfDefinedNodeCase(
            name="null_on_an_attribute_the_node_defines",
            node=_node(attributes=[_attribute()]),
            extension={"kind": "DcimDevice", "attributes": [_attribute(migrate=None)]},
            expected=[
                "DcimDevice.hostname: 'migrate' is not accepted in 'extensions', "
                "set it on the node or generic definition"
            ],
        ),
        ExtensionOfDefinedNodeCase(
            name="null_on_a_relationship_the_node_defines_with_its_own_list",
            node=_node(relationships=[_relationship(migrate=[{"name": "location"}])]),
            extension={"kind": "DcimDevice", "relationships": [_relationship(migrate=None)]},
            expected=[
                "DcimDevice.site: 'migrate' is not accepted in 'extensions', set it on the node or generic definition"
            ],
        ),
        ExtensionOfDefinedNodeCase(
            name="node_null_on_its_own_attribute_beside_an_extension_without_migrate",
            node=_node(attributes=[_attribute(migrate=None)]),
            extension={"kind": "DcimDevice", "attributes": [_attribute(name="serial")]},
            expected=[],
        ),
    ],
    ids=lambda test_case: test_case.name,
)
def test_migrate_on_an_extension_field_is_checked_apart_from_the_node_defined_in_the_same_file(
    test_case: ExtensionOfDefinedNodeCase,
) -> None:
    assert _check(_file(nodes=[test_case.node], extensions=[test_case.extension])) == test_case.expected


@pytest.mark.parametrize(
    "field",
    [
        pytest.param(_attribute(name="hostname", migrate=[{"name": "previous"}]), id="attribute"),
        pytest.param(_relationship(name="site", migrate=[{"name": "previous"}]), id="relationship"),
    ],
)
def test_migrate_on_a_node_field_named_like_a_generic_field_is_accepted_without_the_stored_node(
    field: dict[str, Any],
) -> None:
    is_attribute = "kind" in field
    node = _node(
        inherit_from=["InfraEndpoint"],
        attributes=[field] if is_attribute else [],
        relationships=[] if is_attribute else [field],
    )

    assert _check(_file(nodes=[node], generics=[_generic(relationships=[_relationship(name="site")])])) == []


@dataclass(frozen=True)
class StoredGenericFieldCase:
    name: str
    node_field: dict[str, Any]
    generic: dict[str, Any]
    expected: list[str]


@pytest.mark.parametrize(
    "test_case",
    [
        StoredGenericFieldCase(
            name="relationship_left_out_of_the_generic_file",
            node_field=_relationship(name="site", migrate=[{"name": "location"}]),
            generic=_generic(attributes=[_attribute(name="hostname")]),
            expected=["DcimDevice.site: 'site' is inherited from 'InfraEndpoint', set 'migrate' on the generic"],
        ),
        StoredGenericFieldCase(
            name="attribute_left_out_of_the_generic_file",
            node_field=_attribute(name="hostname", migrate=[{"name": "name"}]),
            generic=_generic(attributes=[], relationships=[_relationship(name="site")]),
            expected=[
                "DcimDevice.hostname: 'hostname' is inherited from 'InfraEndpoint', set 'migrate' on the generic"
            ],
        ),
        StoredGenericFieldCase(
            name="attribute_the_generic_file_marks_absent",
            node_field=_attribute(name="hostname", migrate=[{"name": "name"}]),
            generic=_generic(
                attributes=[_attribute(name="hostname", state="absent")], relationships=[_relationship(name="site")]
            ),
            expected=[],
        ),
    ],
    ids=lambda test_case: test_case.name,
)
def test_inherited_field_check_reads_the_stored_generic_when_the_files_define_it(
    test_case: StoredGenericFieldCase,
) -> None:
    is_attribute = "kind" in test_case.node_field
    node = _node(
        inherit_from=["InfraEndpoint"],
        attributes=[test_case.node_field] if is_attribute else [],
        relationships=[] if is_attribute else [test_case.node_field],
    )

    errors = _check(
        _file(nodes=[node], generics=[test_case.generic]), branch_schema=_branch_schema_with_endpoint_generic()
    )

    assert errors == test_case.expected


def test_inherited_field_check_reads_the_stored_generic_under_its_previous_kind() -> None:
    node = _node(inherit_from=["DcimEndpoint"], attributes=[_attribute(name="hostname", migrate=[{"name": "name"}])])
    generic = _generic(namespace="Dcim", migrate=[{"namespace": "Infra"}], attributes=[], relationships=[])

    errors = _check(_file(nodes=[node], generics=[generic]), branch_schema=_branch_schema_with_endpoint_generic())

    assert errors == ["DcimDevice.hostname: 'hostname' is inherited from 'DcimEndpoint', set 'migrate' on the generic"]


def _branch_schema_with_device(
    generic_fields: list[AttributeSchema | RelationshipSchema],
    device_fields: list[AttributeSchema | RelationshipSchema],
    device_namespace: str = "Dcim",
) -> SchemaBranch:
    schema_branch = SchemaBranch(cache={}, name="main")
    schema_branch.load_schema(
        schema=SchemaRoot(
            generics=[
                GenericSchema(
                    id="stored-endpoint",
                    name="Endpoint",
                    namespace="Infra",
                    attributes=[field for field in generic_fields if isinstance(field, AttributeSchema)],
                    relationships=[field for field in generic_fields if isinstance(field, RelationshipSchema)],
                )
            ],
            nodes=[
                NodeSchema(
                    id="stored-device",
                    name="Device",
                    namespace=device_namespace,
                    inherit_from=["InfraEndpoint"],
                    attributes=[field for field in device_fields if isinstance(field, AttributeSchema)],
                    relationships=[field for field in device_fields if isinstance(field, RelationshipSchema)],
                )
            ],
        )
    )
    return schema_branch


@dataclass(frozen=True)
class StoredNodeFieldCase:
    name: str
    branch_schema: SchemaBranch
    file: dict[str, Any]
    expected: list[str]


def _title_file(**node_fields: Any) -> dict[str, Any]:
    return _file(
        nodes=[
            _node(
                inherit_from=["InfraEndpoint"],
                attributes=[_attribute(name="title", migrate=[{"name": "label"}])],
                **node_fields,
            )
        ],
        generics=[_generic(attributes=[_attribute(name="title", migrate=[{"name": "label"}])])],
    )


def _label(inherited: bool = False) -> AttributeSchema:
    return AttributeSchema(name="label", kind="Text", inherited=inherited)


TITLE_REFUSED = ["DcimDevice.title: 'title' is inherited from 'InfraEndpoint', set 'migrate' on the generic"]


@pytest.mark.parametrize(
    "test_case",
    [
        StoredNodeFieldCase(
            name="attribute_the_node_overrides",
            branch_schema=_branch_schema_with_device(generic_fields=[_label()], device_fields=[_label()]),
            file=_title_file(),
            expected=[],
        ),
        StoredNodeFieldCase(
            name="attribute_the_node_overrides_already_renamed",
            branch_schema=_branch_schema_with_device(
                generic_fields=[AttributeSchema(name="title", kind="Text")],
                device_fields=[AttributeSchema(name="title", kind="Text")],
            ),
            file=_title_file(),
            expected=[],
        ),
        StoredNodeFieldCase(
            name="relationship_the_node_overrides",
            branch_schema=_branch_schema_with_device(
                generic_fields=[RelationshipSchema(name="owner", peer="InfraSite")],
                device_fields=[RelationshipSchema(name="owner", peer="InfraSite")],
            ),
            file=_file(
                nodes=[
                    _node(
                        inherit_from=["InfraEndpoint"],
                        attributes=[],
                        relationships=[_relationship(name="manager", migrate=[{"name": "owner"}])],
                    )
                ],
                generics=[
                    _generic(attributes=[], relationships=[_relationship(name="manager", migrate=[{"name": "owner"}])])
                ],
            ),
            expected=[],
        ),
        StoredNodeFieldCase(
            name="attribute_the_node_overrides_renamed_with_the_node",
            branch_schema=_branch_schema_with_device(
                generic_fields=[_label()], device_fields=[_label()], device_namespace="Infra"
            ),
            file=_title_file(migrate=[{"namespace": "Infra"}]),
            expected=[],
        ),
        StoredNodeFieldCase(
            name="attribute_the_node_inherits_renamed_with_the_node",
            branch_schema=_branch_schema_with_device(
                generic_fields=[_label()], device_fields=[_label(inherited=True)], device_namespace="Infra"
            ),
            file=_title_file(migrate=[{"namespace": "Infra"}]),
            expected=TITLE_REFUSED,
        ),
        StoredNodeFieldCase(
            name="attribute_the_node_inherits",
            branch_schema=_branch_schema_with_device(generic_fields=[_label()], device_fields=[_label(inherited=True)]),
            file=_title_file(),
            expected=TITLE_REFUSED,
        ),
        StoredNodeFieldCase(
            name="own_attribute_renamed_to_an_inherited_name",
            branch_schema=_branch_schema_with_device(
                generic_fields=[AttributeSchema(name="hostname", kind="Text")],
                device_fields=[_label(), AttributeSchema(name="hostname", kind="Text", inherited=True)],
            ),
            file=_file(
                nodes=[
                    _node(
                        inherit_from=["InfraEndpoint"],
                        attributes=[_attribute(name="hostname", migrate=[{"name": "label"}])],
                    )
                ],
                generics=[_generic()],
            ),
            expected=[
                "DcimDevice.hostname: 'hostname' is inherited from 'InfraEndpoint', set 'migrate' on the generic"
            ],
        ),
    ],
    ids=lambda test_case: test_case.name,
)
def test_migrate_on_a_node_field_is_checked_against_the_stored_node(test_case: StoredNodeFieldCase) -> None:
    assert _check(test_case.file, branch_schema=test_case.branch_schema) == test_case.expected


def test_field_name_listed_on_one_node_and_used_on_another_node_is_accepted() -> None:
    errors = _check(
        _file(
            nodes=[
                _node(name="Device", attributes=[_attribute(name="hostname", migrate=[{"name": "name"}])]),
                _node(name="Router", attributes=[_attribute(name="name")]),
            ]
        )
    )

    assert errors == []


@pytest.mark.parametrize(
    "test_case",
    [
        TwoFilesCase(name="null_and_an_empty_list", first=None, second=[]),
        TwoFilesCase(
            name="same_entries_in_a_different_order",
            first=[{"name": "name"}, {"name": "label"}],
            second=[{"name": "label"}, {"name": "name"}],
        ),
    ],
    ids=lambda test_case: test_case.name,
)
def test_two_files_with_the_same_migrate_list_are_accepted(test_case: TwoFilesCase) -> None:
    assert _check(_attribute_migrate_file(test_case.first), _attribute_migrate_file(test_case.second)) == []


def test_two_files_where_one_leaves_out_the_migrate_key_are_accepted() -> None:
    errors = _check(
        _attribute_migrate_file([{"name": "name"}]),
        _file(nodes=[_node(attributes=[_attribute()])]),
    )

    assert errors == []


def test_files_without_migrate_give_no_error() -> None:
    errors = _check(
        _file(
            nodes=[_node(id="stored-device", inherit_from=["InfraEndpoint"], attributes=[_attribute(name="serial")])],
            generics=[_generic()],
            extensions=[{"kind": "BuiltinTag", "attributes": [_attribute(name="color")]}],
        )
    )

    assert errors == []
