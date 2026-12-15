import { BranchStatus } from "@/shared/api/graphql/generated/types";

import { useGetBranches } from "@/entities/branches/ui/queries/get-branches.query";

/** Whether the branch is merged; false while the branches load or when no branch has this name. */
export function useIsBranchMerged(branchName: string): boolean {
  const { data: branches } = useGetBranches();
  return branches?.find((branch) => branch.name === branchName)?.status === BranchStatus.MERGED;
}
