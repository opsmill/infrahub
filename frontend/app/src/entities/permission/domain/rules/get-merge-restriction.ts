import { BranchStatus } from "@/shared/api/graphql/generated/types";

export function getMergeRestriction(status?: BranchStatus): string | undefined {
  if (status === BranchStatus.MERGING) return "Cannot edit objects while the branch is merging.";
  if (status === BranchStatus.MERGE_FAILED)
    return "Cannot edit objects until the failed merge is resolved.";
  return undefined;
}
