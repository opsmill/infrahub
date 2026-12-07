"""A schema file renames an attribute of a generic that the same process loaded with a kind that inherits from it.

Each load builds its candidate from the file over the schema that the registry holds, saves it and runs its
migrations in the process.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.api.schema import build_candidate_from_submitted_schemas
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.update_coordinator import DirectMigrations, SchemaUpdateCoordinator
from infrahub.core.schema_change.enums import SchemaChangeSource
from infrahub.core.schema_change.factory import build_schema_candidate_builder, build_schema_change_application_runner
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.database import InfrahubDatabase

ASSET_KIND = "TestingAsset"
SWITCH_KIND = "TestingSwitch"
SCHEMA_VERTEX_KINDS = ["SchemaNode", "SchemaGeneric", "SchemaAttribute", "SchemaRelationship"]
LOAD_USER_ID = "schema-load-user"

ASSET_AND_SWITCH_FILE: dict[str, Any] = {
    "version": "1.0",
    "generics": [
        {
            "name": "Asset",
            "namespace": "Testing",
            "include_in_menu": False,
            "attributes": [{"name": "serial", "kind": "Text", "unique": True}],
        }
    ],
    "nodes": [
        {
            "name": "Switch",
            "namespace": "Testing",
            "include_in_menu": False,
            "inherit_from": [ASSET_KIND],
            "attributes": [{"name": "name", "kind": "Text"}],
        }
    ],
}


def _renamed_serial_file(serial_id: str) -> dict[str, Any]:
    return {
        "version": "1.0",
        "generics": [
            {
                "name": "Asset",
                "namespace": "Testing",
                "include_in_menu": False,
                "attributes": [{"id": serial_id, "name": "serial_number", "kind": "Text", "unique": True}],
            }
        ],
    }


async def _load_schema_file(db: InfrahubDatabase, branch: Branch, schema_file: dict[str, Any]) -> SchemaCandidate:
    branch_schema = registry.schema.get_schema_branch(name=branch.name)
    submitted = await build_candidate_from_submitted_schemas(
        db=db,
        candidate_builder=build_schema_candidate_builder(),
        branch_schema=branch_schema,
        default_branch_schema=registry.schema.get_schema_branch(name=registry.default_branch),
        schemas=[SchemaRoot(**schema_file)],
    )
    coordinator = SchemaUpdateCoordinator(
        db=db,
        schema_manager=registry.schema,
        rollbacker=GraphRollbacker(db=db),
        migration_runner=SchemaUpdateMigrationRunner(executor=MigrationExecutor.DIRECT),
    )
    runner = build_schema_change_application_runner(
        db=db, executor=coordinator, default_branch_name=registry.default_branch
    )
    await runner.run(
        branch=branch,
        origin_schema=branch_schema.duplicate(),
        candidate=submitted.candidate,
        at=Timestamp(),
        user_id=LOAD_USER_ID,
        source=SchemaChangeSource.USER,
        migrations_run=DirectMigrations(),
    )
    return submitted.candidate


def _attribute_names(schema: SchemaBranch) -> dict[str, list[str]]:
    return {kind: schema.get(name=kind, duplicate=False).attribute_names for kind in (ASSET_KIND, SWITCH_KIND)}


def _uniqueness_constraints(schema: SchemaBranch) -> dict[str, list[list[str]] | None]:
    return {kind: schema.get(name=kind, duplicate=False).uniqueness_constraints for kind in (ASSET_KIND, SWITCH_KIND)}


@dataclass(frozen=True)
class RenameLoads:
    asset_id: str
    serial_id: str
    registry_before_the_rename: SchemaBranch
    registry_after_the_rename: SchemaBranch
    stored_after_the_rename: SchemaBranch
    rename_migrations: list[tuple[str, str]]
    """The name and the path of each migration of the load that renames the attribute."""


class TestLoadARenameOfAGenericAttributeAfterTheLoadOfTheGenericAndAKindThatInheritsIt:
    @pytest.fixture(scope="class")
    async def loads(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> RenameLoads:
        branch = default_branch_scope_class
        core_schema = register_core_models_schema_scope_class.duplicate()

        await _load_schema_file(db=db, branch=branch, schema_file=ASSET_AND_SWITCH_FILE)
        registry_before_the_rename = registry.schema.get_schema_branch(name=branch.name).duplicate()
        asset = registry_before_the_rename.get(name=ASSET_KIND, duplicate=False)
        serial_id = asset.get_attribute(name="serial").get_id()

        candidate = await _load_schema_file(db=db, branch=branch, schema_file=_renamed_serial_file(serial_id=serial_id))

        return RenameLoads(
            asset_id=asset.get_id(),
            serial_id=serial_id,
            registry_before_the_rename=registry_before_the_rename,
            registry_after_the_rename=registry.schema.get_schema_branch(name=branch.name).duplicate(),
            stored_after_the_rename=await registry.schema.load_schema_from_db(
                db=db, branch=branch, schema=core_schema.duplicate()
            ),
            rename_migrations=sorted(
                (migration.migration_name, migration.path.get_path()) for migration in candidate.validation.migrations
            ),
        )

    async def test_the_rename_reaches_the_generic_and_the_kind_that_inherits_it(self, loads: RenameLoads) -> None:
        assert _attribute_names(schema=loads.registry_before_the_rename) == {
            ASSET_KIND: ["serial"],
            SWITCH_KIND: ["name", "serial"],
        }
        for schema in (loads.registry_after_the_rename, loads.stored_after_the_rename):
            assert _attribute_names(schema=schema) == {
                ASSET_KIND: ["serial_number"],
                SWITCH_KIND: ["name", "serial_number"],
            }
            assert _uniqueness_constraints(schema=schema) == {
                ASSET_KIND: [["serial_number__value"]],
                SWITCH_KIND: [["serial_number__value"]],
            }

    async def test_the_rename_adds_no_attribute_to_the_kind_that_inherits_it(self, loads: RenameLoads) -> None:
        assert loads.rename_migrations == [
            ("attribute.name.update", "schema/TestingAsset/serial_number/name"),
            ("node.uniqueness_constraints.update", "schema/TestingAsset/uniqueness_constraints"),
            ("node.uniqueness_constraints.update", "schema/TestingSwitch/uniqueness_constraints"),
        ]

    async def test_the_rename_keeps_the_vertex_of_the_attribute(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, loads: RenameLoads
    ) -> None:
        vertices = await NodeManager.query(
            db=db, schema="SchemaAttribute", branch=default_branch_scope_class, filters={"node__id": loads.asset_id}
        )

        assert [(vertex.id, vertex.name.value) for vertex in vertices] == [(loads.serial_id, "serial_number")]

    async def test_the_graph_is_valid_after_the_loads(self, db: InfrahubDatabase, loads: RenameLoads) -> None:
        await verify_graph(db=db, kinds=SCHEMA_VERTEX_KINDS)
