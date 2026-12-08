from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.api.schema import evaluate_candidate_schemas
from infrahub.core import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.update_coordinator import MigrationExecutor, SchemaUpdateCoordinator
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema import SchemaRoot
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
