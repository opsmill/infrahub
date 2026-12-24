from collections.abc import Generator
from contextlib import contextmanager
from unittest.mock import patch

from infrahub.core.branch import Branch
from infrahub.core.constants import SYSTEM_USER_ID, InfrahubKind
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import DatabaseType, InfrahubDatabase

PREPARE_FOR_REPLANNING_TIMEOUT_SECONDS = 60


async def refresh_planner_statistics(db: InfrahubDatabase) -> None:
    """Resample every index and drop the cached plans, so the next queries are planned against the current graph.

    A test empties the graph and fills it again faster than Neo4j resamples its indexes in the
    background, and a plan made from statistics that still describe the empty graph can scan a whole
    relationship index once per row of a large read.
    """
    if db.db_type != DatabaseType.NEO4J:
        return
    await db.execute_query(
        query="CALL db.prepareForReplanning($timeout_seconds)",
        params={"timeout_seconds": PREPARE_FOR_REPLANNING_TIMEOUT_SECONDS},
        name="refresh_planner_statistics",
    )


@contextmanager
def statistics_refreshed_after_core_schema_writes() -> Generator[None]:
    """Refresh the planner statistics after each write of the core schema, whichever code makes the write.

    A write of a few kinds keeps the cached plans, because the graph stays small enough for them.
    """
    write_schema = SchemaManager.load_schema_to_db

    async def write_schema_and_refresh(
        self: SchemaManager,
        schema: SchemaBranch,
        db: InfrahubDatabase,
        branch: Branch | str | None = None,
        limit: list[str] | None = None,
        user_id: str = SYSTEM_USER_ID,
        at: Timestamp | None = None,
    ) -> None:
        await write_schema(self, schema=schema, db=db, branch=branch, limit=limit, user_id=user_id, at=at)
        # The statistics leave out the uncommitted changes of a transaction, so a refresh inside one would not help.
        if limit is None and schema.has(name=InfrahubKind.NODE) and not db.is_transaction:
            await refresh_planner_statistics(db=db)

    with patch.object(SchemaManager, "load_schema_to_db", write_schema_and_refresh):
        yield
