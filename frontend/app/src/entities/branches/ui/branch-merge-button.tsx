import { Button } from "@infrahub/ui";
import { useState } from "react";
import { toast } from "react-toastify";

import { BranchStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import type { BranchDetail } from "@/entities/branches/domain/model/branch";
import { useNavigateAfterBranchRemoval } from "@/entities/branches/ui/hooks/use-navigate-after-branch-removal";
import {
  buildGitStatusRefreshNavigationState,
  useRefreshBranchGitStatusOnTaskEnd,
} from "@/entities/branches/ui/hooks/use-refresh-branch-git-status-on-task-end";
import { useGetBranchActionState } from "@/entities/branches/ui/queries/get-branch-action-state.query";
import { useMergeBranch } from "@/entities/branches/ui/queries/merge-branch.mutation";
import { useConfig } from "@/entities/config/ui/config-provider";
import { BRANCH_MERGE_WORKFLOW, TASK_ONGOING_STATES } from "@/entities/tasks/domain/model/task";

type BranchMergeButtonProps = {
  branch: BranchDetail;
};

export const BranchMergeButton = ({ branch }: BranchMergeButtonProps) => {
  const { isAuthenticated } = useAuth();
  const config = useConfig();
  const { navigateToPage } = useNavigateAfterBranchRemoval();
  const [isMergeRequested, setIsMergeRequested] = useState(false);

  const { isPending, data } = useGetBranchActionState({
    branchName: branch.name,
    workflow: [BRANCH_MERGE_WORKFLOW],
    state: TASK_ONGOING_STATES,
  });

  const mergeMutation = useMergeBranch();
  useRefreshBranchGitStatusOnTaskEnd(mergeMutation.data?.taskId ?? null);

  const hasOngoingTask = (data?.ongoingTaskCount ?? 0) > 0;
  const isDisabled =
    !isAuthenticated ||
    isPending ||
    !!branch.is_default ||
    branch.status === BranchStatus.MERGED ||
    isMergeRequested ||
    hasOngoingTask;

  const handleSubmit = async () => {
    setIsMergeRequested(true);

    try {
      const { taskId } = await mergeMutation.mutateAsync({ branchName: branch.name });

      const deleteBranchAfterMerge = config.main.delete_branch_after_merge;

      const message = deleteBranchAfterMerge
        ? `Branch merge requested! Branch '${branch.name}' will be automatically deleted.`
        : "Branch merge requested!";

      toast(<Alert type={ALERT_TYPES.SUCCESS} message={message} />, {
        toastId: "alert-success",
      });

      if (deleteBranchAfterMerge) {
        // Leaving the page unmounts the refresh above, so the task id travels with the navigation.
        navigateToPage("/branches", branch.name, {
          state: taskId ? buildGitStatusRefreshNavigationState(taskId) : undefined,
        });
      }
      // No manual refetch needed: `useMergeBranch` invalidates
      // `branchesQueryKeys.all`, which covers the action-state query above.
    } catch (error) {
      console.error(error);
      setIsMergeRequested(false);
      const message =
        error instanceof Error && error.message
          ? error.message
          : "An error occurred while merging the branch";
      toast(<Alert type={ALERT_TYPES.ERROR} message={message} />);
    }
  };

  return (
    <Button
      isDisabled={isDisabled}
      onPress={handleSubmit}
      variant="active"
      className="flex items-center gap-2"
    >
      Merge
      <Icon icon="mdi:check" />
    </Button>
  );
};
