from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.rebase.constants import REBASE_EDGE_BATCH_SIZE
from infrahub.core.rebase.graph_rebaser import BranchGraphRebaser
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase


async def rebase_branch_graph(*, db: InfrahubDatabase, branch: Branch, at: Timestamp | None = None) -> None:
    """Rebase the edges of a branch and the branch itself, without the checks and the schema part of a rebase.

    The branch object is changed and saved: it starts at the rebase time and its status is `OPEN`.

    Args:
        db: A database that is not in a transaction, because each pass over the edges commits its own batches.
        branch: The branch to rebase.
        at: The rebase time, which is the present when it is omitted.

    """
    rebase_at = Timestamp(at)
    graph_rebaser = BranchGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE)

    await graph_rebaser.move(branch=branch, at=rebase_at)

    branch.branched_from = rebase_at.to_string()
    branch.status = BranchStatus.OPEN
    await branch.save(db=db)

    await graph_rebaser.delete_closed_edges(branch=branch, at=rebase_at)
    await graph_rebaser.remove_start_times(branch=branch)
