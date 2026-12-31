from __future__ import annotations

from typing import TYPE_CHECKING

from tests.helpers.test_app import TestInfrahubApp

from infrahub.core.branch.data_deleter import BranchDataDeleter
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.core.timestamp import current_timestamp
from infrahub.proposed_change.tasks import cancel_proposed_changes_branch

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase


async def _open_proposed_change(client: InfrahubClient, branch_name: str, name: str) -> None:
    proposed_change = await client.create(
        kind=InfrahubKind.PROPOSEDCHANGE,
        data={"source_branch": branch_name, "destination_branch": "main", "name": name},
    )
    await proposed_change.save()


async def _get_states(client: InfrahubClient, branch_name: str) -> dict[str, str]:
    proposed_changes = await client.filters(kind=InfrahubKind.PROPOSEDCHANGE, source_branch__value=branch_name)
    return {proposed_change.name.value: proposed_change.state.value for proposed_change in proposed_changes}


class TestCancelProposedChangesOfDeletedBranch(TestInfrahubApp):
    async def test_cancels_every_proposed_change_of_the_deleted_branch(
        self, client: InfrahubClient, db: InfrahubDatabase, initialize_registry: None, prefect_test_fixture: None
    ) -> None:
        branch = await create_branch(branch_name="cancel-deleted", db=db)
        await _open_proposed_change(client=client, branch_name=branch.name, name="before the deletion")
        await BranchDataDeleter(
            db=db, batch_size=100, schema_change_records=build_schema_change_repository(db=db)
        ).delete(branch=branch)

        await cancel_proposed_changes_branch(branch_name=branch.name, created_before=current_timestamp())

        assert await _get_states(client=client, branch_name=branch.name) == {"before the deletion": "canceled"}

    async def test_keeps_the_proposed_change_of_a_branch_created_again_with_the_same_name(
        self, client: InfrahubClient, db: InfrahubDatabase, initialize_registry: None, prefect_test_fixture: None
    ) -> None:
        deleted = await create_branch(branch_name="cancel-recreated", db=db)
        await _open_proposed_change(client=client, branch_name=deleted.name, name="before the deletion")
        await BranchDataDeleter(
            db=db, batch_size=100, schema_change_records=build_schema_change_repository(db=db)
        ).delete(branch=deleted)
        deleted_at = current_timestamp()
        await create_branch(branch_name=deleted.name, db=db)

        await cancel_proposed_changes_branch(branch_name=deleted.name, created_before=deleted_at)
        assert await _get_states(client=client, branch_name=deleted.name) == {"before the deletion": "canceled"}

        # Infrahub accepts one open proposed change per branch name, so the first one has to be canceled before this one.
        await _open_proposed_change(client=client, branch_name=deleted.name, name="after the deletion")
        await cancel_proposed_changes_branch(branch_name=deleted.name, created_before=deleted_at)

        assert await _get_states(client=client, branch_name=deleted.name) == {
            "before the deletion": "canceled",
            "after the deletion": "open",
        }
