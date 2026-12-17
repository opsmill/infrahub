from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub_sdk.protocols import CoreGenericRepository

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient


class RepositoryWithoutCommitError(Exception):
    """The repository that holds a check has no commit on the branch, so its checks cannot run."""


@dataclass(frozen=True, kw_only=True)
class RepositoryAtCommit:
    repository_id: str
    name: str
    kind: str
    commit: str


async def load_repository_at_commit(
    *, client: InfrahubClient, repository_id: str, branch: str, commit: str | None = None
) -> RepositoryAtCommit:
    """Return the repository with the commit its checks run from: ``commit`` when given, else its commit on the branch.

    Raises:
        RepositoryWithoutCommitError: when no commit is given and the repository has no commit on the branch.

    """
    repository = await client.get(kind=CoreGenericRepository, id=repository_id, branch=branch)
    resolved_commit = commit or repository.commit.value
    if not resolved_commit:
        raise RepositoryWithoutCommitError(f"The repository {repository.name.value} has no commit on branch {branch}")
    return RepositoryAtCommit(
        repository_id=repository_id, name=repository.name.value, kind=repository.get_kind(), commit=resolved_commit
    )
