from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub_sdk.exceptions import SchemaNotFoundError

from infrahub.core.constants import InfrahubKind
from infrahub.core.registry import registry
from infrahub.exceptions import BranchNeedsRebaseError

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase


async def branch_has_check_instances(db: InfrahubDatabase, branch_name: str) -> bool:
    """Whether the schema of the branch has the check instance kind, which a branch gets only once it is rebased.

    The branch is loaded first, because the schema manager registers an empty schema for a branch it has not loaded.
    """
    await registry.get_branch(db=db, branch=branch_name)
    return registry.schema.get_schema_branch(name=branch_name).has(name=InfrahubKind.CHECKINSTANCE)


async def ensure_branch_has_check_instances(db: InfrahubDatabase, branch_name: str) -> None:
    """Refuse to run check definitions on a branch whose schema has no check instance kind.

    Raises:
        BranchNeedsRebaseError: When the branch must be rebased before check definitions can run on it.

    """
    if not await branch_has_check_instances(db=db, branch_name=branch_name):
        raise BranchNeedsRebaseError(
            identifier=branch_name, message=f"Rebase the branch {branch_name} to run check definitions on it"
        )


async def client_branch_has_check_instances(client: InfrahubClient, branch_name: str) -> bool:
    """Whether the schema of the branch, as the SDK client loads it, has the check instance kind.

    For processes without a database session; the client fetches the schema again when its cached copy lacks the kind,
    so a branch rebased since the last fetch is seen as rebased.
    """
    try:
        await client.schema.get(kind=InfrahubKind.CHECKINSTANCE, branch=branch_name)
    except SchemaNotFoundError:
        return False
    return True
