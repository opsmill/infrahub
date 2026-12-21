from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from infrahub.core import registry
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.cleared_fields import SchemaFieldClears
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.update_coordinator import DirectMigrations, SchemaUpdateCoordinator
from infrahub.core.schema_change.candidate import SchemaCandidate, SchemaCandidateBuilder
from infrahub.core.schema_change.enums import SchemaChangeSource
from infrahub.core.schema_change.factory import (
    build_schema_candidate_builder,
    build_schema_change_application_runner,
    build_schema_change_repository,
)
from infrahub.core.schema_change.submitted_candidate import build_candidate_from_schemas
from infrahub.core.timestamp import Timestamp
from tests.helpers.planner_statistics import refresh_planner_statistics
from tests.helpers.stored_schema_copy import active_stored_schema_copies

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema import SchemaRoot
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


def build_direct_coordinator(db: InfrahubDatabase) -> SchemaUpdateCoordinator:
    """Build the coordinator that saves a schema update and runs its migrations in this process."""
    return SchemaUpdateCoordinator(
        db=db,
        schema_manager=registry.schema,
        rollbacker=GraphRollbacker(db=db),
        migration_runner=SchemaUpdateMigrationRunner(
            executor=MigrationExecutor.DIRECT, record_store=build_schema_change_repository(db=db)
        ),
    )


class OperationDroppingCandidateBuilder(SchemaCandidateBuilder):
    """Builds the candidate of a schema file as its parent does, then drops its operations and keeps its diff."""

    def from_schema_root(
        self,
        *,
        branch_schema: SchemaBranch,
        schema_root: SchemaRoot,
        default_branch_schema: SchemaBranch,
        enforce_update_support: bool = True,
        clears: SchemaFieldClears,
    ) -> SchemaCandidate:
        candidate = super().from_schema_root(
            branch_schema=branch_schema,
            schema_root=schema_root,
            default_branch_schema=default_branch_schema,
            enforce_update_support=enforce_update_support,
            clears=clears,
        )
        return replace(candidate, operations=[])


async def build_operation_dropping_candidate_builder() -> OperationDroppingCandidateBuilder:
    builder = build_schema_candidate_builder()
    return OperationDroppingCandidateBuilder(
        clearer=builder.clearer,
        operation_builder=builder.operation_builder,
        applier=builder.applier,
        comparer=builder.comparer,
        linker=builder.linker,
    )


SCHEMA_FILE_VERSION = "1.0"
NO_FIELD_CLEARS = SchemaFieldClears()


def build_schema_file(schema_root: SchemaRoot) -> dict[str, Any]:
    """Return the schema root as the file that a schema load submits."""
    schema_root.version = SCHEMA_FILE_VERSION
    return schema_root.model_dump(exclude_unset=True)


def kind_definition(
    name: str,
    *,
    attributes: Sequence[dict[str, Any]] = (),
    relationships: Sequence[dict[str, Any]] = (),
    **properties: Any,
) -> dict[str, Any]:
    """Return a node or a generic of the `Testing` namespace, out of the menu, with these fields and other properties."""
    return {
        "name": name,
        "namespace": "Testing",
        "include_in_menu": False,
        "attributes": list(attributes),
        "relationships": list(relationships),
        **properties,
    }


def attribute_id(branch: Branch, kind: str, name: str) -> str:
    """Return the ID that the schema of a branch in the registry gives an attribute of a kind."""
    return (
        registry.schema.get_schema_branch(name=branch.name).get(name=kind, duplicate=False).get_attribute(name).get_id()
    )


def renamed_attribute(branch: Branch, kind: str, attribute: dict[str, Any], new_name: str) -> dict[str, Any]:
    """Return the definition of an attribute with another name, identified by the ID that the schema of the branch gives it."""
    return {**attribute, "id": attribute_id(branch=branch, kind=kind, name=attribute["name"]), "name": new_name}


def schema_file(*nodes: dict[str, Any], generics: Sequence[dict[str, Any]] = ()) -> dict[str, Any]:
    """Return a schema file that holds these nodes and generics, as a schema load submits it."""
    return {"version": SCHEMA_FILE_VERSION, "generics": list(generics), "nodes": list(nodes)}


def widget_file(attributes: list[dict[str, Any]], description: str | None = None) -> dict[str, Any]:
    """Return a schema file that holds the widget kind with these attributes."""
    widget: dict[str, Any] = {
        "name": "Widget",
        "namespace": "Testing",
        "include_in_menu": False,
        "attributes": attributes,
    }
    if description is not None:
        widget["description"] = description
    return {"version": SCHEMA_FILE_VERSION, "nodes": [widget]}


async def load_schema_on_branch(
    db: InfrahubDatabase, branch: Branch, schema: SchemaRoot, clears: SchemaFieldClears = NO_FIELD_CLEARS
) -> None:
    """Load a schema on a branch the way the schema load endpoint does, running its migrations in this process.

    `clears` holds the nulls of the schema file, which `schema` cannot hold.
    """
    branch_schema = registry.schema.get_schema_branch(name=branch.name)
    candidate = build_candidate_from_schemas(
        candidate_builder=build_schema_candidate_builder(),
        branch_schema=branch_schema,
        default_branch_schema=registry.schema.get_schema_branch(name=registry.default_branch),
        schemas=[schema.model_copy(deep=True)],
        clears=clears,
    )
    runner = build_schema_change_application_runner(
        db=db,
        executor=build_direct_coordinator(db=db),
        default_branch_name=registry.default_branch,
    )
    await runner.run(
        branch=branch,
        origin_schema=branch_schema.duplicate(),
        candidate=candidate,
        at=Timestamp(),
        user_id=SYSTEM_USER_ID,
        source=SchemaChangeSource.USER,
        migrations_run=DirectMigrations(),
    )


async def store_default_branch_schema(*, db: InfrahubDatabase, default_branch: Branch | None = None) -> None:
    """Write the schema that the registry holds for the default branch to the database, then register it as stored.

    The test application keeps the core schema in memory only, and a merge reads the schema that the default branch
    had when the branch was created from the database. While copies of stored schemas are kept, a later store of the
    same schema on a graph that holds only the root and the branches writes a copy of the graph of the first store.
    """
    default_branch = default_branch or registry.get_branch_from_registry(branch=registry.default_branch)
    schema = registry.schema.get_schema_branch(name=default_branch.name)

    async def store(at: Timestamp) -> None:
        await registry.schema.load_schema_to_db(schema=schema, branch=default_branch, db=db, at=at)
        # The read below loads every schema vertex the write created, which a plan made for a smaller graph reads slowly.
        await refresh_planner_statistics(db=db)

    copies = active_stored_schema_copies()
    if copies is not None:
        await copies.store(db=db, schema_hash=schema.get_hash(), store=store)
    else:
        await store(Timestamp())
    registry.schema.set_schema_branch(
        name=default_branch.name, schema=await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    )
    default_branch.update_schema_hash()
    await default_branch.save(db=db)
