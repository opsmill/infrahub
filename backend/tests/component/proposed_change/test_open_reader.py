from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import InfrahubKind
from infrahub.core.manager import NodeManager
from infrahub.proposed_change.constants import ProposedChangeState
from infrahub.proposed_change.open_reader import OpenProposedChangeReader
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase


@pytest.mark.usefixtures("register_core_models_schema")
async def test_only_the_open_proposed_changes_of_the_source_branch_are_found(
    db: InfrahubDatabase, default_branch: Branch
) -> None:
    proposed_changes = {
        (source_branch, state): await create_and_save(
            db=db,
            schema=InfrahubKind.PROPOSEDCHANGE,
            name=f"{source_branch}-{state.value}",
            source_branch=source_branch,
            destination_branch=default_branch.name,
            state=state.value,
        )
        for source_branch, state in [
            ("devices", ProposedChangeState.OPEN),
            ("devices", ProposedChangeState.CLOSED),
            ("devices", ProposedChangeState.MERGED),
            ("sites", ProposedChangeState.OPEN),
        ]
    }
    reader = OpenProposedChangeReader(db=db, node_manager=NodeManager)

    assert await reader.find_open_ids(source_branch="devices") == [
        proposed_changes["devices", ProposedChangeState.OPEN].id
    ]
    assert await reader.find_open_ids(source_branch="sites") == [proposed_changes["sites", ProposedChangeState.OPEN].id]
    assert await reader.find_open_ids(source_branch="circuits") == []
