from collections.abc import Iterable
from typing import Any

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.database import InfrahubDatabase


async def create_branches_in_bulk(db: InfrahubDatabase, names: Iterable[str], **fields: Any) -> list[Branch]:
    """Store open branches in one query, sharing the default branch schema hash, without loading their schemas."""
    schema_hash = registry.schema.get_schema_branch(name=registry.default_branch).get_hash_full()
    branches = [
        Branch(
            name=name,
            status=BranchStatus.OPEN,
            hierarchy_level=2,
            description=f"Branch {name}",
            is_default=False,
            sync_with_git=False,
            is_isolated=True,
            schema_hash=schema_hash,
            **fields,
        )
        for name in names
    ]
    await db.execute_query(
        query="""
        MATCH (root:Root)
        UNWIND $props AS prop
        CREATE (n:Branch)-[:IS_PART_OF]->(root)
        SET n = prop
        """,
        params={"props": [branch.to_db() for branch in branches]},
    )
    return branches
