from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from infrahub.core.constants import InfrahubKind, RepositoryInternalStatus
from infrahub.core.merge.repository_merge_dispatcher import RepositoryMergeDispatcher
from infrahub.core.protocols import CoreReadOnlyRepository
from infrahub.core.timestamp import Timestamp
from infrahub.git.models import GitRepositoryMerge
from infrahub.workflows.catalogue import GIT_REPOSITORIES_MERGE

BRANCHED_FROM = "2026-01-01T00:00:00.000000Z"
COMMIT_C1 = "1" * 40
COMMIT_C2 = "2" * 40
COMMIT_C3 = "3" * 40


def _make_readonly_repo(
    *, repo_id: str, name: str = "ro-repo", ref: str = "main", commit: str = COMMIT_C1
) -> MagicMock:
    repo = MagicMock()
    repo.id = repo_id
    repo.name = SimpleNamespace(value=name)
    repo.ref = SimpleNamespace(value=ref)
    repo.commit = SimpleNamespace(value=commit)
    repo.internal_status = SimpleNamespace(value=RepositoryInternalStatus.ACTIVE.value)
    return repo


def _make_dispatcher() -> tuple[RepositoryMergeDispatcher, AsyncMock, MagicMock, MagicMock]:
    source_branch = MagicMock()
    source_branch.name = "feature"
    source_branch.get_branched_from.return_value = BRANCHED_FROM

    destination_branch = MagicMock()
    destination_branch.name = "main"
    destination_branch.get_uuid.return_value = uuid4()

    workflow = AsyncMock()
    dispatcher = RepositoryMergeDispatcher(
        db=MagicMock(),
        source_branch=source_branch,
        destination_branch=destination_branch,
        workflow=workflow,
        state_for_session=MagicMock(),
        sleep=AsyncMock(),
    )
    return dispatcher, workflow, source_branch, destination_branch


def _make_fake_query(
    *,
    source_branch: MagicMock,
    destination_branch: MagicMock,
    repo_in_main: MagicMock,
    repo_in_branch: MagicMock,
    repo_at_branch_point: MagicMock | None,
) -> Any:
    async def fake_query(
        *,
        schema: Any,
        db: Any,
        branch: Any = None,
        at: Timestamp | None = None,
        filters: dict[str, Any] | None = None,
    ) -> list[MagicMock]:
        assert schema is CoreReadOnlyRepository
        if branch is source_branch:
            return [repo_in_branch]
        if at == Timestamp(BRANCHED_FROM) and branch is destination_branch:
            return [repo_at_branch_point] if repo_at_branch_point is not None else []
        return [repo_in_main]

    return fake_query


async def test_merge_readonly_repo_skips_when_branch_did_not_change_ref_or_commit() -> None:
    """A branch created before a new import on main must not overwrite main with the older commit."""
    dispatcher, workflow, source_branch, destination_branch = _make_dispatcher()
    repo_id = str(uuid4())

    fake_query = _make_fake_query(
        source_branch=source_branch,
        destination_branch=destination_branch,
        repo_in_main=_make_readonly_repo(repo_id=repo_id, ref="main", commit=COMMIT_C2),
        repo_in_branch=_make_readonly_repo(repo_id=repo_id, ref="main", commit=COMMIT_C1),
        repo_at_branch_point=_make_readonly_repo(repo_id=repo_id, ref="main", commit=COMMIT_C1),
    )

    with patch("infrahub.core.merge.repository_merge_dispatcher.NodeManager.query", side_effect=fake_query):
        await dispatcher.merge_core_read_only_repositories(context=MagicMock())

    workflow.submit_workflow.assert_not_awaited()


async def test_merge_readonly_repo_submits_when_branch_changed_ref() -> None:
    """When the branch changed the repository ref, the merge submits the branch ref and commit."""
    dispatcher, workflow, source_branch, destination_branch = _make_dispatcher()
    repo_id = str(uuid4())
    context = MagicMock()

    fake_query = _make_fake_query(
        source_branch=source_branch,
        destination_branch=destination_branch,
        repo_in_main=_make_readonly_repo(repo_id=repo_id, ref="main", commit=COMMIT_C2),
        repo_in_branch=_make_readonly_repo(repo_id=repo_id, ref="release-2", commit=COMMIT_C3),
        repo_at_branch_point=_make_readonly_repo(repo_id=repo_id, ref="main", commit=COMMIT_C1),
    )

    with patch("infrahub.core.merge.repository_merge_dispatcher.NodeManager.query", side_effect=fake_query):
        await dispatcher.merge_core_read_only_repositories(context=context)

    workflow.submit_workflow.assert_awaited_once_with(
        workflow=GIT_REPOSITORIES_MERGE,
        context=context,
        parameters={
            "model": GitRepositoryMerge(
                repository_id=repo_id,
                repository_name="ro-repo",
                source_branch="feature",
                destination_branch="main",
                destination_branch_id=str(destination_branch.get_uuid()),
                internal_status=RepositoryInternalStatus.ACTIVE.value,
                repository_kind=InfrahubKind.READONLYREPOSITORY,
                source_commit=COMMIT_C3,
                source_ref="release-2",
            )
        },
    )


async def test_merge_readonly_repo_skips_when_already_matching_destination() -> None:
    """When the branch already has the same ref and commit as main, no merge workflow is needed."""
    dispatcher, workflow, source_branch, destination_branch = _make_dispatcher()
    repo_id = str(uuid4())

    fake_query = _make_fake_query(
        source_branch=source_branch,
        destination_branch=destination_branch,
        repo_in_main=_make_readonly_repo(repo_id=repo_id, ref="main", commit=COMMIT_C2),
        repo_in_branch=_make_readonly_repo(repo_id=repo_id, ref="main", commit=COMMIT_C2),
        repo_at_branch_point=_make_readonly_repo(repo_id=repo_id, ref="main", commit=COMMIT_C1),
    )

    with patch("infrahub.core.merge.repository_merge_dispatcher.NodeManager.query", side_effect=fake_query):
        await dispatcher.merge_core_read_only_repositories(context=MagicMock())

    workflow.submit_workflow.assert_not_awaited()
