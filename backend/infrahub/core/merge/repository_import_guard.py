from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch.enums import BranchStatus
from infrahub.exceptions import MergeRepositoryImportError, ValidationError
from infrahub.git.sync_status import BranchImportVerdict

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.git.sync_status import RepositoryBranchSyncStatusReader


class RepositoryImportGuard:
    """Refuse to merge or to rebase a branch while the import of a repository on it does not allow the operation."""

    def __init__(self, status_reader: RepositoryBranchSyncStatusReader) -> None:
        self.status_reader = status_reader

    async def verify(self, branch: Branch) -> None:
        """Raise when an import on `branch` failed, has not completed, or tracks a ref missing from the remote.

        Raises:
            MergeRepositoryImportError: When at least one repository's import blocks the merge.

        """
        statuses = await self.status_reader.list_statuses_on_branch(branch=branch)
        blocking = [status for status in statuses if status.verdict.blocks_merge]
        if not blocking:
            return

        def named(verdict: BranchImportVerdict) -> list[str]:
            return sorted(status.repository_name for status in blocking if status.verdict == verdict)

        raise MergeRepositoryImportError(
            failed_repositories=named(BranchImportVerdict.FAILED),
            incomplete_repositories=named(BranchImportVerdict.INCOMPLETE),
            ref_missing_repositories={
                status.repository_name: status.tracked_ref
                for status in blocking
                if status.verdict == BranchImportVerdict.REF_MISSING
            },
        )

    async def refuse_rebase(self, branch: Branch) -> None:
        """Raise when the import of a repository on `branch` has not finished.

        An import that failed, or that tracks a ref missing from the remote, writes nothing more and refuses no rebase.

        Raises:
            ValidationError: When the import of at least one repository has not finished.

        """
        # A branch with this status refuses the writes of an import, so only a rebase lets the user import again.
        if branch.status == BranchStatus.NEED_REBASE:
            return
        statuses = await self.status_reader.list_statuses_on_branch(branch=branch)
        repository_names = sorted(
            status.repository_name for status in statuses if status.verdict == BranchImportVerdict.INCOMPLETE
        )
        if not repository_names:
            return
        quoted_names = ", ".join(f"'{name}'" for name in repository_names)
        raise ValidationError(
            f"Cannot rebase branch '{branch.name}', because the import of these repositories has not finished on it: "
            f"{quoted_names}. Wait for the import, or reimport the current commit if it does not finish. Then retry."
        )
