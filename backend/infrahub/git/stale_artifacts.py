from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub_sdk.exceptions import MergeInProgressError

from infrahub.core.merge.write_block_waiter import WriteBlockWaitOutcome
from infrahub.workflows.catalogue import REQUEST_ARTIFACT_DEFINITION_GENERATE

if TYPE_CHECKING:
    import logging

    from infrahub_sdk.protocols import CoreArtifact

    from infrahub.context import InfrahubContext
    from infrahub.core.merge.write_block_waiter import MergeWriteBlockWaiter
    from infrahub.services.adapters.workflow import InfrahubWorkflow

    from .models import RequestArtifactDefinitionGenerate


class StaleArtifactCleaner:
    """Delete the artifacts whose target is not a member of the target group of their artifact definition."""

    def __init__(
        self,
        merge_waiter: MergeWriteBlockWaiter,
        workflow: InfrahubWorkflow,
        log: logging.Logger | logging.LoggerAdapter[logging.Logger],
    ) -> None:
        self.merge_waiter = merge_waiter
        self.workflow = workflow
        self.log = log

    async def clean(
        self, *, artifacts: list[CoreArtifact], request: RequestArtifactDefinitionGenerate, context: InfrahubContext
    ) -> None:
        """Delete the artifacts that the request found stale.

        When the merge of another branch blocks a deletion, wait for that merge to end and request a new cleanup.
        Any other failure is logged, and the artifact stays until the next cleanup of its definition.
        """
        merging_branch = await self._delete_until_blocked(artifacts=artifacts, branch=request.branch)
        if merging_branch is None:
            return

        self.log.info(
            f"The merge of branch {merging_branch} blocks the deletion of stale artifacts on branch {request.branch}; "
            "waiting for the merge to end"
        )
        outcome = await self.merge_waiter.wait()
        if outcome is not WriteBlockWaitOutcome.LIFTED:
            reason = (
                "a merge failed, and an administrator has to run `infrahub recover merge`"
                if outcome is WriteBlockWaitOutcome.MERGE_FAILED
                else "the merge was not seen to end within the time limit"
            )
            self.log.warning(
                f"The remaining stale artifacts of {request.artifact_definition_name} stay on branch {request.branch}: "
                f"{reason}. Once the branch accepts writes again, generate every artifact of the definition to delete them"
            )
            return

        # The merge can put a target back in the group, so a new request reads the members and the artifacts again.
        await self.workflow.submit_workflow(
            workflow=REQUEST_ARTIFACT_DEFINITION_GENERATE,
            context=context,
            parameters={"model": request.model_copy(update={"members": [], "cleanup_only": True})},
        )

    async def _delete_until_blocked(self, *, artifacts: list[CoreArtifact], branch: str) -> str | None:
        """Return the branch whose merge blocks the deletions, or None when every deletion was tried."""
        for artifact in artifacts:
            target_id = artifact.object.id
            reason = (
                f"its target {target_id} is no longer a member of the definition's targets"
                if target_id
                else "its target was deleted"
            )
            try:
                await artifact.delete()
            # A deletion can fail in ways this code cannot list, and one failure must not keep the other artifacts.
            except Exception as exc:
                # A merge leaves its source branch read-only unless it fails, so waiting for it would rarely help.
                if isinstance(exc, MergeInProgressError) and exc.merging_branch != branch:
                    return exc.merging_branch
                self.log.warning(
                    f"Failed to delete stale artifact {artifact.id} ({artifact.name.value}) on branch {branch}",
                    exc_info=True,
                )
            else:
                self.log.info(f"Deleted artifact {artifact.id} ({artifact.name.value}) on branch {branch}: {reason}")
        return None
