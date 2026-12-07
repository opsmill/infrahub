from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.api.schema import build_candidate_from_schemas
from infrahub.core import registry
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.update_coordinator import DirectMigrations, SchemaUpdateCoordinator
from infrahub.core.schema_change.enums import SchemaChangeSource
from infrahub.core.schema_change.factory import build_schema_candidate_builder, build_schema_change_application_runner
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema import SchemaRoot
    from infrahub.database import InfrahubDatabase


async def load_schema_on_branch(db: InfrahubDatabase, branch: Branch, schema: SchemaRoot) -> None:
    """Load a schema on a branch the way the schema load endpoint does, running its migrations in this process."""
    branch_schema = registry.schema.get_schema_branch(name=branch.name)
    candidate = build_candidate_from_schemas(
        candidate_builder=build_schema_candidate_builder(),
        branch_schema=branch_schema,
        default_branch_schema=registry.schema.get_schema_branch(name=registry.default_branch),
        schemas=[schema.model_copy(deep=True)],
    )
    runner = build_schema_change_application_runner(
        db=db,
        executor=SchemaUpdateCoordinator(
            db=db,
            schema_manager=registry.schema,
            rollbacker=GraphRollbacker(db=db),
            migration_runner=SchemaUpdateMigrationRunner(executor=MigrationExecutor.DIRECT),
        ),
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
