import { Button } from "@infrahub/ui";
import { toast } from "react-toastify";

import { BranchStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import type { BranchDetail } from "@/entities/branches/domain/model/branch";
import { useRefreshBranchGitStatusOnTaskEnd } from "@/entities/branches/ui/hooks/use-refresh-branch-git-status-on-task-end";
import { useGetBranchActionState } from "@/entities/branches/ui/queries/get-branch-action-state.query";
import { useRebaseBranch } from "@/entities/branches/ui/queries/rebase-branch.mutation";
import { BRANCH_REBASE_WORKFLOW, TASK_ONGOING_STATES } from "@/entities/tasks/domain/model/task";

type BranchRebaseButtonProps = {
  branch: BranchDetail;
};

export const BranchRebaseButton = ({ branch }: BranchRebaseButtonProps) => {
  const { isAuthenticated } = useAuth();
  const rebaseBranchMutation = useRebaseBranch();
  useRefreshBranchGitStatusOnTaskEnd(rebaseBranchMutation.data?.relatedTaskId ?? null);

  const { isPending, data, refetch } = useGetBranchActionState({
    branchName: branch.name,
    workflow: [BRANCH_REBASE_WORKFLOW],
    state: TASK_ONGOING_STATES,
  });

  const hasOngoingTask = (data?.ongoingTaskCount ?? 0) > 0;
  const isDisabled =
    !isAuthenticated ||
    isPending ||
    !!branch.is_default ||
    branch.status === BranchStatus.MERGED ||
    hasOngoingTask;

  const handleRebase = () => {
    rebaseBranchMutation.mutate(
      {
        branchName: branch.name,
        waitUntilCompletion: false,
      },
      {
        onSuccess: async () => {
          toast(<Alert type={ALERT_TYPES.SUCCESS} message="Branch rebase requested!" />, {
            toastId: "alert-success",
          });
          await refetch();
        },
        onError: (error) => {
          console.error("Error while rebasing branch: ", error);
          const message =
            error instanceof Error && error.message
              ? error.message
              : "An error occurred while rebasing the branch";
          toast(<Alert type={ALERT_TYPES.ERROR} message={message} />);
        },
      }
    );
  };

  return (
    <Button
      isDisabled={isDisabled}
      onPress={handleRebase}
      variant="outline"
      className="flex items-center gap-2"
    >
      Rebase
      <Icon icon="mdi:counterclockwise-arrows" />
    </Button>
  );
};
