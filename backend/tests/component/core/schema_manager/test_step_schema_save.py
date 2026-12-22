"""A schema built by applying operations to the default branch's schema is saved by kind and name.

Each save applies its operations to the schema that the default branch holds after the save before it.
The operations name a kind, an attribute or a relationship, and hold no ID.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import HashableModelState
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, SchemaRoot
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
from infrahub.core.schema_change.enums import SchemaOperationNodeType, SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from tests.helpers.schema import save_schema

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.database import InfrahubDatabase

ASSET_KIND = "TestingAsset"
SWITCH_KIND = "TestingSwitch"
ROUTER_KIND = "TestingRouter"
TEST_KINDS = (ASSET_KIND, SWITCH_KIND, ROUTER_KIND)
SAVE_USER_ID = "schema-save-user"


def _asset(serial: AttributeSchema, asset_id: str | None = None) -> GenericSchema:
    return GenericSchema(id=asset_id, name="Asset", namespace="Testing", include_in_menu=False, attributes=[serial])


def _serial(name: str = "serial", serial_id: str | None = None) -> AttributeSchema:
    return AttributeSchema(id=serial_id, name=name, kind="Text", unique=True)


def _switch(attributes: list[AttributeSchema]) -> NodeSchema:
    return NodeSchema(
        name="Switch",
        namespace="Testing",
        include_in_menu=False,
        inherit_from=[ASSET_KIND],
        attributes=[AttributeSchema(name="name", kind="Text"), *attributes],
    )


def _router() -> NodeSchema:
    return NodeSchema(
        name="Router",
        namespace="Testing",
        include_in_menu=False,
        inherit_from=[ASSET_KIND],
        attributes=[AttributeSchema(name="name", kind="Text")],
    )


REMOVE_PORTS = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_REMOVE,
    kind=SWITCH_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="ports",
)
ADD_PORTS = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_ADD,
    kind=SWITCH_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="ports",
    value={"name": "ports", "kind": "Text", "optional": True},
)
RELABEL_PORTS = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind=SWITCH_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="ports",
    property_name="label",
    value="Port names",
)
ADD_ASSET = SchemaOperation(
    operation_type=SchemaOperationType.NODE_ADD,
    kind=ASSET_KIND,
    node_type=SchemaOperationNodeType.GENERIC,
    value={
        "name": "Asset",
        "namespace": "Testing",
        "include_in_menu": False,
        "attributes": [{"name": "serial", "kind": "Text", "unique": True}],
    },
)
ADD_SWITCH = SchemaOperation(
    operation_type=SchemaOperationType.NODE_ADD,
    kind=SWITCH_KIND,
    node_type=SchemaOperationNodeType.NODE,
    value={
        "name": "Switch",
        "namespace": "Testing",
        "include_in_menu": False,
        "inherit_from": [ASSET_KIND],
        "attributes": [{"name": "name", "kind": "Text"}],
    },
)
ADD_ROUTER = SchemaOperation(
    operation_type=SchemaOperationType.NODE_ADD,
    kind=ROUTER_KIND,
    node_type=SchemaOperationNodeType.NODE,
    value={
        "name": "Router",
        "namespace": "Testing",
        "include_in_menu": False,
        "inherit_from": [ASSET_KIND],
        "attributes": [{"name": "name", "kind": "Text"}],
    },
)
ADD_ASSET_TAG = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_ADD,
    kind=ASSET_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="asset_tag",
    value={"name": "asset_tag", "kind": "Text", "unique": True},
)
RENAME_ASSET_TAG = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind=ASSET_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="asset_tag",
    property_name="name",
    value="tag",
)
RENAME_SERIAL = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind=ASSET_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="serial",
    property_name="name",
    value="serial_number",
)


async def _save_operations(
    db: InfrahubDatabase, branch: Branch, operations: Sequence[SchemaOperation]
) -> SchemaCandidate:
    """Apply the operations to the schema that the branch holds in the registry, and save the difference."""
    branch_schema = registry.schema.get_schema_branch(name=branch.name)
    candidate = build_schema_candidate_builder().from_operations(
        branch_schema=branch_schema, operations=operations, default_branch_schema=branch_schema
    )
    assert candidate.validation.errors == []
    await registry.schema.update_schema_branch(
        schema=candidate.schema,
        db=db,
        branch=branch,
        diff=candidate.validation.diff,
        at=Timestamp(),
        user_id=SAVE_USER_ID,
    )
    return candidate


async def _read_stored_schema(db: InfrahubDatabase, branch: Branch, core_schema: SchemaBranch) -> SchemaBranch:
    """Read every kind that the database stores for the branch into a copy of the core schema."""
    return await registry.schema.load_schema_from_db(db=db, branch=branch, schema=core_schema.duplicate())


def _lay_schema_file_over(schema: SchemaBranch, schema_root: SchemaRoot) -> SchemaBranch:
    expected = schema.duplicate()
    expected.load_schema(schema=schema_root)
    expected.process()
    return expected


def _differing_kinds(expected: SchemaBranch, stored: SchemaBranch) -> list[str]:
    return SchemaCandidateComparer().differing_kinds(direct_load_schema=expected, applied_schema=stored)


def _element_ids(schema: SchemaBranch) -> frozenset[str]:
    ids: set[str] = set()
    for kind in TEST_KINDS:
        if not schema.has(name=kind):
            continue
        node = schema.get(name=kind, duplicate=False)
        ids.update(item.id for item in [node, *node.attributes, *node.relationships] if item.id)
    return frozenset(ids)


async def _attribute_vertex_ids(
    db: InfrahubDatabase, branch: Branch, kind_id: str, name: str, at: Timestamp | None = None
) -> list[str]:
    vertices = await NodeManager.query(
        db=db,
        schema="SchemaAttribute",
        branch=branch,
        at=at,
        filters={"name__value": name, "node__id": kind_id},
    )
    return sorted(vertex.id for vertex in vertices)


@dataclass(frozen=True)
class RemoveThenAddSaves:
    at_start: Timestamp
    stored_at_start: SchemaBranch
    stored_after_removal: SchemaBranch
    stored_after_addition: SchemaBranch
    stored_after_relabel: SchemaBranch

    @property
    def switch_id(self) -> str:
        return self.stored_at_start.get(name=SWITCH_KIND, duplicate=False).get_id()

    @property
    def ports_id_at_start(self) -> str:
        return self.stored_at_start.get(name=SWITCH_KIND, duplicate=False).get_attribute(name="ports").get_id()


class TestRemoveThenAddAnAttribute:
    @pytest.fixture(scope="class")
    async def saves(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> RemoveThenAddSaves:
        branch = default_branch_scope_class
        core_schema = register_core_models_schema_scope_class.duplicate()
        await save_schema(
            db=db,
            schema=SchemaRoot(
                generics=[_asset(serial=_serial())],
                nodes=[_switch(attributes=[AttributeSchema(name="ports", kind="Number", optional=True)])],
            ),
        )
        at_start = Timestamp()
        stored_at_start = await _read_stored_schema(db=db, branch=branch, core_schema=core_schema)

        await _save_operations(db=db, branch=branch, operations=[REMOVE_PORTS])
        stored_after_removal = await _read_stored_schema(db=db, branch=branch, core_schema=core_schema)

        await _save_operations(db=db, branch=branch, operations=[ADD_PORTS])
        stored_after_addition = await _read_stored_schema(db=db, branch=branch, core_schema=core_schema)

        await _save_operations(db=db, branch=branch, operations=[RELABEL_PORTS])
        stored_after_relabel = await _read_stored_schema(db=db, branch=branch, core_schema=core_schema)

        return RemoveThenAddSaves(
            at_start=at_start,
            stored_at_start=stored_at_start,
            stored_after_removal=stored_after_removal,
            stored_after_addition=stored_after_addition,
            stored_after_relabel=stored_after_relabel,
        )

    async def test_the_removal_deletes_the_attribute_from_the_stored_schema(self, saves: RemoveThenAddSaves) -> None:
        expected = _lay_schema_file_over(
            schema=saves.stored_at_start,
            schema_root=SchemaRoot(
                nodes=[
                    _switch(
                        attributes=[
                            AttributeSchema(name="ports", kind="Number", optional=True, state=HashableModelState.ABSENT)
                        ]
                    )
                ]
            ),
        )

        assert saves.stored_at_start.get(name=SWITCH_KIND, duplicate=False).attribute_names == [
            "name",
            "ports",
            "serial",
        ]
        assert saves.stored_after_removal.get(name=SWITCH_KIND, duplicate=False).attribute_names == ["name", "serial"]
        assert _differing_kinds(expected=expected, stored=saves.stored_after_removal) == []

    async def test_the_addition_stores_the_new_definition_under_the_removed_name(
        self, saves: RemoveThenAddSaves
    ) -> None:
        expected = _lay_schema_file_over(
            schema=saves.stored_after_removal,
            schema_root=SchemaRoot(
                nodes=[_switch(attributes=[AttributeSchema(name="ports", kind="Text", optional=True)])]
            ),
        )

        ports = saves.stored_after_addition.get(name=SWITCH_KIND, duplicate=False).get_attribute(name="ports")
        assert (ports.kind, ports.optional, ports.label) == ("Text", True, "Ports")
        assert _differing_kinds(expected=expected, stored=saves.stored_after_addition) == []

    async def test_the_added_attribute_gets_an_id_that_the_stored_schema_never_held(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, saves: RemoveThenAddSaves
    ) -> None:
        ids_before_the_addition = _element_ids(schema=saves.stored_at_start) | _element_ids(
            schema=saves.stored_after_removal
        )
        ports = saves.stored_after_addition.get(name=SWITCH_KIND, duplicate=False).get_attribute(name="ports")

        assert saves.ports_id_at_start in ids_before_the_addition
        assert ports.id is not None
        assert ports.id not in ids_before_the_addition
        assert await _attribute_vertex_ids(
            db=db, branch=default_branch_scope_class, kind_id=saves.switch_id, name="ports", at=saves.at_start
        ) == [saves.ports_id_at_start]

    async def test_a_later_save_changes_the_vertex_of_the_added_attribute(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, saves: RemoveThenAddSaves
    ) -> None:
        added = saves.stored_after_addition.get(name=SWITCH_KIND, duplicate=False).get_attribute(name="ports")
        relabelled = saves.stored_after_relabel.get(name=SWITCH_KIND, duplicate=False).get_attribute(name="ports")

        assert (relabelled.id, relabelled.kind, relabelled.label) == (added.id, "Text", "Port names")
        assert await _attribute_vertex_ids(
            db=db, branch=default_branch_scope_class, kind_id=saves.switch_id, name="ports"
        ) == [added.id]

    async def test_the_graph_is_valid_after_the_saves(self, db: InfrahubDatabase, saves: RemoveThenAddSaves) -> None:
        await verify_graph(db=db, kinds=INTERNAL_SCHEMA_NODE_KINDS)


@dataclass(frozen=True)
class RenameOnGenericSaves:
    stored_at_start: SchemaBranch
    stored_before_the_rename: SchemaBranch
    stored_after_the_rename: SchemaBranch

    @property
    def asset_id(self) -> str:
        return self.stored_at_start.get(name=ASSET_KIND, duplicate=False).get_id()

    @property
    def serial_id_before_the_rename(self) -> str:
        return self.stored_before_the_rename.get(name=ASSET_KIND, duplicate=False).get_attribute(name="serial").get_id()


class TestRenameAUniqueAttributeOfAGenericAfterAKindThatInheritsItWasAdded:
    """The generic is stored by an earlier save than each kind that inherits from it."""

    @pytest.fixture(scope="class")
    async def saves(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> RenameOnGenericSaves:
        branch = default_branch_scope_class
        core_schema = register_core_models_schema_scope_class.duplicate()
        await save_schema(db=db, schema=SchemaRoot(generics=[_asset(serial=_serial())]))
        await save_schema(db=db, schema=SchemaRoot(nodes=[_switch(attributes=[])]))
        stored_at_start = await _read_stored_schema(db=db, branch=branch, core_schema=core_schema)

        await _save_operations(db=db, branch=branch, operations=[ADD_ROUTER])
        stored_before_the_rename = await _read_stored_schema(db=db, branch=branch, core_schema=core_schema)

        await _save_operations(db=db, branch=branch, operations=[RENAME_SERIAL])
        stored_after_the_rename = await _read_stored_schema(db=db, branch=branch, core_schema=core_schema)

        return RenameOnGenericSaves(
            stored_at_start=stored_at_start,
            stored_before_the_rename=stored_before_the_rename,
            stored_after_the_rename=stored_after_the_rename,
        )

    async def test_the_added_kind_is_stored_with_ids_that_the_stored_schema_never_held(
        self, saves: RenameOnGenericSaves
    ) -> None:
        expected = _lay_schema_file_over(schema=saves.stored_at_start, schema_root=SchemaRoot(nodes=[_router()]))
        router = saves.stored_before_the_rename.get(name=ROUTER_KIND, duplicate=False)
        router_name = router.get_attribute(name="name")

        assert not saves.stored_at_start.has(name=ROUTER_KIND)
        assert router.attribute_names == ["name", "serial"]
        assert router.id is not None
        assert router_name.id is not None
        assert not {router.id, router_name.id} & _element_ids(schema=saves.stored_at_start)
        assert _differing_kinds(expected=expected, stored=saves.stored_before_the_rename) == []

    async def test_the_rename_reaches_the_generic_and_every_kind_that_inherits_it(
        self, saves: RenameOnGenericSaves
    ) -> None:
        expected = _lay_schema_file_over(
            schema=saves.stored_before_the_rename,
            schema_root=SchemaRoot(
                generics=[
                    _asset(
                        asset_id=saves.asset_id,
                        serial=_serial(name="serial_number", serial_id=saves.serial_id_before_the_rename),
                    )
                ]
            ),
        )

        stored = saves.stored_after_the_rename
        assert {
            kind: (
                stored.get(name=kind, duplicate=False).attribute_names,
                stored.get(name=kind, duplicate=False).uniqueness_constraints,
                stored.get(name=kind, duplicate=False).human_friendly_id,
            )
            for kind in TEST_KINDS
        } == {
            ASSET_KIND: (["serial_number"], [["serial_number__value"]], ["serial_number__value"]),
            SWITCH_KIND: (["name", "serial_number"], [["serial_number__value"]], ["serial_number__value"]),
            ROUTER_KIND: (["name", "serial_number"], [["serial_number__value"]], ["serial_number__value"]),
        }
        assert _differing_kinds(expected=expected, stored=stored) == []

    async def test_the_rename_keeps_the_vertex_of_the_attribute(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, saves: RenameOnGenericSaves
    ) -> None:
        asset = saves.stored_after_the_rename.get(name=ASSET_KIND, duplicate=False)

        assert asset.get_attribute(name="serial_number").id == saves.serial_id_before_the_rename
        assert await _attribute_vertex_ids(
            db=db, branch=default_branch_scope_class, kind_id=saves.asset_id, name="serial_number"
        ) == [saves.serial_id_before_the_rename]
        assert (
            await _attribute_vertex_ids(db=db, branch=default_branch_scope_class, kind_id=saves.asset_id, name="serial")
            == []
        )

    async def test_the_graph_is_valid_after_the_saves(self, db: InfrahubDatabase, saves: RenameOnGenericSaves) -> None:
        await verify_graph(db=db, kinds=INTERNAL_SCHEMA_NODE_KINDS)


@dataclass(frozen=True)
class RenameOfAnInheritedAttributeSaves:
    stored_before_the_rename: SchemaBranch
    stored_after_the_rename: SchemaBranch
    registry_after_the_rename: SchemaBranch
    renamed_from: str
    rename_migrations: list[tuple[str, str]]
    """The name and the path of each migration of the rename."""

    @property
    def asset_id(self) -> str:
        return self.stored_before_the_rename.get(name=ASSET_KIND, duplicate=False).get_id()

    @property
    def attribute_id_before_the_rename(self) -> str:
        asset = self.stored_before_the_rename.get(name=ASSET_KIND, duplicate=False)
        return asset.get_attribute(name=self.renamed_from).get_id()


async def _save_the_rename(
    db: InfrahubDatabase, branch: Branch, core_schema: SchemaBranch, rename: SchemaOperation, renamed_from: str
) -> RenameOfAnInheritedAttributeSaves:
    stored_before_the_rename = await _read_stored_schema(db=db, branch=branch, core_schema=core_schema)
    candidate = await _save_operations(db=db, branch=branch, operations=[rename])
    stored_after_the_rename = await _read_stored_schema(db=db, branch=branch, core_schema=core_schema)
    return RenameOfAnInheritedAttributeSaves(
        stored_before_the_rename=stored_before_the_rename,
        stored_after_the_rename=stored_after_the_rename,
        registry_after_the_rename=registry.schema.get_schema_branch(name=branch.name).duplicate(),
        renamed_from=renamed_from,
        rename_migrations=sorted(
            (migration.migration_name, migration.path.get_path()) for migration in candidate.validation.migrations
        ),
    )


def _attribute_names(schema: SchemaBranch, kinds: Sequence[str]) -> dict[str, list[str]]:
    return {kind: schema.get(name=kind, duplicate=False).attribute_names for kind in kinds}


def _uniqueness_constraints(schema: SchemaBranch, kinds: Sequence[str]) -> dict[str, list[list[str]] | None]:
    return {kind: schema.get(name=kind, duplicate=False).uniqueness_constraints for kind in kinds}


class TestRenameAUniqueAttributeOfAGenericSavedWithAKindThatInheritsIt:
    """One save stores the generic and a kind that inherits from it."""

    @pytest.fixture(scope="class")
    async def saves(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> RenameOfAnInheritedAttributeSaves:
        branch = default_branch_scope_class
        core_schema = register_core_models_schema_scope_class.duplicate()
        await _save_operations(db=db, branch=branch, operations=[ADD_ASSET, ADD_SWITCH])

        return await _save_the_rename(
            db=db, branch=branch, core_schema=core_schema, rename=RENAME_SERIAL, renamed_from="serial"
        )

    async def test_the_rename_reaches_the_generic_and_the_kind_that_inherits_it(
        self, saves: RenameOfAnInheritedAttributeSaves
    ) -> None:
        kinds = [ASSET_KIND, SWITCH_KIND]
        expected = _lay_schema_file_over(
            schema=saves.stored_before_the_rename,
            schema_root=SchemaRoot(
                generics=[
                    _asset(
                        asset_id=saves.asset_id,
                        serial=_serial(name="serial_number", serial_id=saves.attribute_id_before_the_rename),
                    )
                ]
            ),
        )

        assert _attribute_names(schema=saves.stored_before_the_rename, kinds=kinds) == {
            ASSET_KIND: ["serial"],
            SWITCH_KIND: ["name", "serial"],
        }
        for schema in (saves.stored_after_the_rename, saves.registry_after_the_rename):
            assert _attribute_names(schema=schema, kinds=kinds) == {
                ASSET_KIND: ["serial_number"],
                SWITCH_KIND: ["name", "serial_number"],
            }
            assert _uniqueness_constraints(schema=schema, kinds=kinds) == {
                ASSET_KIND: [["serial_number__value"]],
                SWITCH_KIND: [["serial_number__value"]],
            }
            assert _differing_kinds(expected=expected, stored=schema) == []

    async def test_the_rename_adds_no_attribute_to_the_kind_that_inherits_it(
        self, saves: RenameOfAnInheritedAttributeSaves
    ) -> None:
        assert saves.rename_migrations == [
            ("attribute.name.update", "schema/TestingAsset/serial_number/name"),
            ("node.uniqueness_constraints.update", "schema/TestingAsset/uniqueness_constraints"),
            ("node.uniqueness_constraints.update", "schema/TestingSwitch/uniqueness_constraints"),
        ]

    async def test_the_rename_keeps_the_vertex_of_the_attribute(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, saves: RenameOfAnInheritedAttributeSaves
    ) -> None:
        asset = saves.stored_after_the_rename.get(name=ASSET_KIND, duplicate=False)

        assert asset.get_attribute(name="serial_number").id == saves.attribute_id_before_the_rename
        assert await _attribute_vertex_ids(
            db=db, branch=default_branch_scope_class, kind_id=saves.asset_id, name="serial_number"
        ) == [saves.attribute_id_before_the_rename]
        assert (
            await _attribute_vertex_ids(db=db, branch=default_branch_scope_class, kind_id=saves.asset_id, name="serial")
            == []
        )

    async def test_the_graph_is_valid_after_the_saves(
        self, db: InfrahubDatabase, saves: RenameOfAnInheritedAttributeSaves
    ) -> None:
        await verify_graph(db=db, kinds=INTERNAL_SCHEMA_NODE_KINDS)


class TestRenameAUniqueAttributeThatAGenericGainedAfterAKindInheritedFromIt:
    """One save adds an attribute to a generic that a stored kind inherits from, and a kind that inherits from it."""

    @pytest.fixture(scope="class")
    async def saves(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> RenameOfAnInheritedAttributeSaves:
        branch = default_branch_scope_class
        core_schema = register_core_models_schema_scope_class.duplicate()
        await save_schema(db=db, schema=SchemaRoot(generics=[_asset(serial=_serial())]))
        await save_schema(db=db, schema=SchemaRoot(nodes=[_switch(attributes=[])]))
        await _save_operations(db=db, branch=branch, operations=[ADD_ASSET_TAG, ADD_ROUTER])

        return await _save_the_rename(
            db=db, branch=branch, core_schema=core_schema, rename=RENAME_ASSET_TAG, renamed_from="asset_tag"
        )

    async def test_the_rename_reaches_the_generic_and_every_kind_that_inherits_it(
        self, saves: RenameOfAnInheritedAttributeSaves
    ) -> None:
        assert _attribute_names(schema=saves.stored_before_the_rename, kinds=TEST_KINDS) == {
            ASSET_KIND: ["serial", "asset_tag"],
            SWITCH_KIND: ["name", "serial", "asset_tag"],
            ROUTER_KIND: ["name", "serial", "asset_tag"],
        }
        assert _uniqueness_constraints(schema=saves.stored_before_the_rename, kinds=[ASSET_KIND, ROUTER_KIND]) == {
            ASSET_KIND: [["serial__value"], ["asset_tag__value"]],
            ROUTER_KIND: [["serial__value"], ["asset_tag__value"]],
        }
        for schema in (saves.stored_after_the_rename, saves.registry_after_the_rename):
            assert _attribute_names(schema=schema, kinds=TEST_KINDS) == {
                ASSET_KIND: ["serial", "tag"],
                SWITCH_KIND: ["name", "serial", "tag"],
                ROUTER_KIND: ["name", "serial", "tag"],
            }
            assert _uniqueness_constraints(schema=schema, kinds=[ASSET_KIND, ROUTER_KIND]) == {
                ASSET_KIND: [["serial__value"], ["tag__value"]],
                ROUTER_KIND: [["serial__value"], ["tag__value"]],
            }
        assert _differing_kinds(expected=saves.stored_after_the_rename, stored=saves.registry_after_the_rename) == []

    async def test_the_rename_adds_no_attribute_to_the_kinds_that_inherit_it(
        self, saves: RenameOfAnInheritedAttributeSaves
    ) -> None:
        assert saves.rename_migrations == [
            ("attribute.name.update", "schema/TestingAsset/tag/name"),
            ("node.uniqueness_constraints.update", "schema/TestingAsset/uniqueness_constraints"),
            ("node.uniqueness_constraints.update", "schema/TestingRouter/uniqueness_constraints"),
        ]

    async def test_the_rename_keeps_the_vertex_of_the_attribute(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, saves: RenameOfAnInheritedAttributeSaves
    ) -> None:
        asset = saves.stored_after_the_rename.get(name=ASSET_KIND, duplicate=False)

        assert asset.get_attribute(name="tag").id == saves.attribute_id_before_the_rename
        assert await _attribute_vertex_ids(
            db=db, branch=default_branch_scope_class, kind_id=saves.asset_id, name="tag"
        ) == [saves.attribute_id_before_the_rename]
        assert (
            await _attribute_vertex_ids(
                db=db, branch=default_branch_scope_class, kind_id=saves.asset_id, name="asset_tag"
            )
            == []
        )

    async def test_the_graph_is_valid_after_the_saves(
        self, db: InfrahubDatabase, saves: RenameOfAnInheritedAttributeSaves
    ) -> None:
        await verify_graph(db=db, kinds=INTERNAL_SCHEMA_NODE_KINDS)


async def test_a_save_links_each_inherited_attribute_to_the_attribute_of_the_generic_before_the_schema_is_read_back(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    await _save_operations(db=db, branch=default_branch, operations=[ADD_ASSET, ADD_SWITCH])
    branch_schema = registry.schema.get_schema_branch(name=default_branch.name)
    candidate = build_schema_candidate_builder().from_operations(
        branch_schema=branch_schema, operations=[ADD_ASSET_TAG, ADD_ROUTER], default_branch_schema=branch_schema
    )

    await registry.schema.update_schema_to_db(
        schema=candidate.schema,
        db=db,
        branch=default_branch,
        diff=candidate.validation.diff,
        at=Timestamp(),
        user_id=SAVE_USER_ID,
    )

    asset = candidate.schema.get(name=ASSET_KIND, duplicate=False)
    attribute_ids = {attribute.name: attribute.get_id() for attribute in asset.attributes}
    assert sorted(attribute_ids) == ["asset_tag", "serial"]
    assert {
        kind: {
            attribute.name: attribute.source_attribute_id
            for attribute in candidate.schema.get(name=kind, duplicate=False).attributes
            if attribute.inherited
        }
        for kind in (SWITCH_KIND, ROUTER_KIND)
    } == {SWITCH_KIND: attribute_ids, ROUTER_KIND: attribute_ids}
