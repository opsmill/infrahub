from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.api.schema import evaluate_candidate_schemas
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.update_coordinator import MigrationExecutor, SchemaUpdateCoordinator
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Iterable

    from infrahub.core.schema import SchemaRoot
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


async def load_schema_on_branch(db: InfrahubDatabase, branch: Branch, schema: SchemaRoot) -> None:
    """Load a schema on a branch the way the schema load endpoint does, running its migrations in this process."""
    branch_schema = registry.schema.get_schema_branch(name=branch.name)
    candidate_schema, result = evaluate_candidate_schemas(
        branch_schema=branch_schema, schemas_to_evaluate=[schema.model_copy(deep=True)]
    )
    origin_schema = branch_schema.duplicate()
    await SchemaUpdateCoordinator(db=db, schema_manager=registry.schema, rollbacker=GraphRollbacker(db=db)).execute(
        branch=branch,
        origin_schema=origin_schema,
        rollback_schema=origin_schema,
        candidate_schema=candidate_schema,
        at=Timestamp(),
        migration_executor=MigrationExecutor.DIRECT,
        diff=result.diff,
        migrations=result.migrations,
        limit=result.diff.all,
        update_db=True,
        update_registry=True,
    )


async def store_the_registry_schema(db: InfrahubDatabase, branch: Branch) -> None:
    """Store the whole registry schema of a branch with its hash, as a deployed database holds it, and cache it back."""
    async with db.start_transaction() as dbt:
        await registry.schema.load_schema_to_db(
            schema=registry.schema.get_schema_branch(name=branch.name), branch=branch, db=dbt, at=Timestamp()
        )
    registry.schema.set_schema_branch(
        name=branch.name, schema=await registry.schema.load_schema_from_db(db=db, branch=branch)
    )
    branch.update_schema_hash()
    await branch.save(db=db)


async def store_the_registry_schema_hash(db: InfrahubDatabase, branch_names: Iterable[str]) -> None:
    """Store the registry schema hash of each branch, as a workflow that changes the schema outside a schema load does."""
    for branch_name in branch_names:
        branch = await Branch.get_by_name(db=db, name=branch_name)
        branch.update_schema_hash()
        await branch.save(db=db)


LAB_NAMESPACE = "Lab"


def lab_node_schema(name: str) -> dict[str, Any]:
    """Return a schema payload holding one node of the namespace no shared fixture uses."""
    return {
        "version": "1.0",
        "nodes": [
            {
                "name": name,
                "namespace": LAB_NAMESPACE,
                "attributes": [{"name": "name", "kind": "Text", "unique": True}],
            }
        ],
    }


def lab_node_names(schema: SchemaBranch) -> set[str]:
    return {name for name in schema.node_names if name.startswith(LAB_NAMESPACE)}
