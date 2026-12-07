from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from git.repo import Repo
from infrahub_sdk.exceptions import GraphQLError

from infrahub.core.constants import InfrahubKind, RepositoryInternalStatus
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from infrahub.core.node import Node
from infrahub.git import InfrahubRepository
from tests.adapters.delivery_state import build_idle_delivery_state
from tests.helpers.file_repo import FileRepo
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices

REPOSITORY_NAME = "car-dealership-during-a-merge"
NEW_BRANCH = "branch-pushed-during-a-merge"
MERGE_IN_PROGRESS_TEXT = "A merge is currently in progress; writes are temporarily blocked. Please retry shortly."


class TestSyncBranchDuringMerge(TestInfrahubApp):
    @pytest.fixture
    def remote_repository(self, tmp_path: Path) -> FileRepo:
        """A remote that no other test reads, because the test adds a branch to it."""
        sources_directory = tmp_path / "sources"
        sources_directory.mkdir()
        return FileRepo(name="car-dealership", sources_directory=sources_directory)

    async def test_branch_refused_during_a_merge_is_imported_by_the_next_synchronization(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        remote_repository: FileRepo,
        git_repos_dir: Path,
        import_every_remote_branch: None,
    ) -> None:
        obj = await Node.init(schema=InfrahubKind.REPOSITORY, db=db)
        await obj.new(
            db=db,
            name=REPOSITORY_NAME,
            description="test repository",
            location=remote_repository.path,
            internal_status=RepositoryInternalStatus.ACTIVE.value,
        )
        await obj.save(db=db)
        repo = await InfrahubRepository.new(
            id=obj.id,
            name=REPOSITORY_NAME,
            location=remote_repository.path,
            client=client,
            infrahub_branch_name="main",
        )
        # The branch is created after the clone so the sync treats it as a new remote branch.
        Repo(remote_repository.path).git.branch(NEW_BRANCH, "main")
        merge_write_blocker = MergeWriteBlocker(cache=service.cache)
        await merge_write_blocker.set(
            branch="branch-being-merged", state=MergeProtectionState.MERGING, applies_schema_changes=True
        )

        try:
            with pytest.raises(GraphQLError, match=re.escape(MERGE_IN_PROGRESS_TEXT)) as refused:
                await repo.collect_pending_imports(state=build_idle_delivery_state(repository_id=str(repo.id)))
        finally:
            await merge_write_blocker.delete()

        assert [error["message"] for error in refused.value.errors] == [MERGE_IN_PROGRESS_TEXT]
        assert NEW_BRANCH not in await client.branch.all()
        assert NEW_BRANCH not in repo.get_branches_from_local(include_worktree=False)

        collected = await repo.collect_pending_imports(state=build_idle_delivery_state(repository_id=str(repo.id)))

        assert [pending.infrahub_branch_name for pending in collected.imports] == [NEW_BRANCH]
        assert collected.failed_imports == []
        branch = await client.branch.get(branch_name=NEW_BRANCH)
        assert branch.sync_with_git is True
        assert NEW_BRANCH in repo.get_branches_from_local(include_worktree=False)
