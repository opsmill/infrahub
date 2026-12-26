import { BranchStatus } from "@/shared/api/graphql/generated/types";

import { useBranchStatus } from "@/entities/branches/ui/hooks/use-branch-status";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { canStartMergeCheck } from "@/entities/schema-changes/domain/rules/can-start-merge-check";

export type MergeIntoMain =
  /** The branch is the default branch, which merges into no other branch, or the default branch is loading. */
  | { state: "NONE" }
  | { state: "OPEN"; mainBranchName: string; canStartCheck: boolean }
  /** The branch can no longer be merged, and `reason` says why. */
  | { state: "CLOSED"; mainBranchName: string; reason: string };

/** Whether the branch can still be merged into the default branch. */
export function useMergeIntoMain(branchName: string): MergeIntoMain {
  const defaultBranch = useDefaultBranch();
  const status = useBranchStatus(branchName);

  if (!defaultBranch || branchName === defaultBranch.name) return { state: "NONE" };
  const mainBranchName = defaultBranch.name;

  if (status === BranchStatus.MERGED) {
    return {
      state: "CLOSED",
      mainBranchName,
      reason: `${branchName} is merged into ${mainBranchName}, so its merge cannot be checked again.`,
    };
  }
  if (status === "NOT_FOUND") {
    return {
      state: "CLOSED",
      mainBranchName,
      reason: `${branchName} no longer exists, so its merge into ${mainBranchName} cannot be checked.`,
    };
  }
  const canStartCheck = canStartMergeCheck(status);
  return { state: "OPEN", mainBranchName, canStartCheck };
}
