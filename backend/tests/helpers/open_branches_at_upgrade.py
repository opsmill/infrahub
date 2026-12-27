"""The state of a database after an upgrade from a version that stored no schema change for a schema load."""

from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import InfrahubKind
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_RECORDS_GRAPH_VERSION
from infrahub.core.schema_change.factory import build_schema_change_repository

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

GRAPH_VERSION_BEFORE_THE_UPGRADE = SCHEMA_CHANGE_RECORDS_GRAPH_VERSION - 1
"""The last graph version of a database whose schema loads stored no schema change."""

RECORD_DELETION_BATCH_SIZE = 100

ATTRIBUTE_OF_THE_CORE_SCHEMA_UPDATE = "description"
"""The attribute of the tag kind that the version before the upgrade does not have."""


def remove_attribute_of_the_core_schema_update(schema_branch: SchemaBranch) -> None:
    """Give the core schema the state of the version before the upgrade, so that the core schema update has a change to make."""
    tag = schema_branch.get_node(name=InfrahubKind.TAG)
    tag.attributes = [
        attribute for attribute in tag.attributes if attribute.name != ATTRIBUTE_OF_THE_CORE_SCHEMA_UPDATE
    ]
    schema_branch.set(name=InfrahubKind.TAG, schema=tag)
    schema_branch.process()


async def upgrade_with_open_branches(db: InfrahubDatabase, default_branch: Branch, branches: Sequence[Branch]) -> None:
    """Leave the default branch and the open branches as an upgrade leaves them, once their schemas are loaded.

    No schema change is stored for any of these branches, and each open branch needs the rebase of the upgrade. The branch
    objects that are given hold the new values, so that a later schema load on one of them saves these values too.
    """
    records = build_schema_change_repository(db=db)
    for branch in (default_branch, *branches):
        await records.delete_branch_schema_changes(branch=branch.name, batch_size=RECORD_DELETION_BATCH_SIZE)
    for branch in branches:
        branch.graph_version = GRAPH_VERSION_BEFORE_THE_UPGRADE
        branch.status = BranchStatus.NEED_UPGRADE_REBASE
        await branch.save(db=db)
