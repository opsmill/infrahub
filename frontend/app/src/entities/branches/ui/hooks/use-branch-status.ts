import type { BranchStatus } from "@/shared/api/graphql/generated/types";

import { useGetBranches } from "@/entities/branches/ui/queries/get-branches.query";

/**
 * The status of the branch: NOT_FOUND when no branch has this name, for example once a merge deleted
 * it, and undefined while the branches load.
 */
export function useBranchStatus(branchName: string): BranchStatus | "NOT_FOUND" | undefined {
  const { data: branches } = useGetBranches();
  if (!branches) return undefined;
  return branches.find((branch) => branch.name === branchName)?.status ?? "NOT_FOUND";
}
