from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from tests.helpers.branch_edges import StoredEdge, read_edges

if TYPE_CHECKING:
    from infrahub.core.branch.enums import BranchStatus
    from infrahub.core.models import SchemaBranchHash
    from infrahub.database import InfrahubDatabase


@dataclass(frozen=True)
class BranchState:
    """What the database holds for a branch at one time."""

    status: BranchStatus
    branched_from: str | None
    rebase_started_at: str | None
    status_before_rebase: BranchStatus | None
    schema_hash: SchemaBranchHash | None
    schema_changed_at: str | None
    edges: dict[str, StoredEdge]


async def read_branch_state(db: InfrahubDatabase, branch_name: str) -> BranchState:
    stored = await Branch.get_by_name(db=db, name=branch_name)
    return BranchState(
        status=stored.status,
        branched_from=stored.branched_from,
        rebase_started_at=stored.rebase_started_at,
        status_before_rebase=stored.status_before_rebase,
        schema_hash=stored.schema_hash,
        schema_changed_at=stored.schema_changed_at,
        edges=await read_edges(db=db, branch_name=branch_name),
    )
