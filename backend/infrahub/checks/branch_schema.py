from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.constants import InfrahubKind
from infrahub.core.registry import registry

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


async def branch_has_check_instances(db: InfrahubDatabase, branch_name: str) -> bool:
    """Whether the schema of the branch has the check instance kind, which a branch gets only once it is rebased.

    The branch is loaded first, because the schema manager registers an empty schema for a branch it has not loaded.
    """
    await registry.get_branch(db=db, branch=branch_name)
    return registry.schema.get_schema_branch(name=branch_name).has(name=InfrahubKind.CHECKINSTANCE)
