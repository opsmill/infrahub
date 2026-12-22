import { BranchStatus } from "@/shared/api/graphql/generated/types";

import type { BranchListItem } from "@/entities/branches/domain/model/branch";

export function getActiveMergeStatus(branches: BranchListItem[]) {
  if (branches.some((branch) => branch.status === BranchStatus.MERGE_FAILED))
    return BranchStatus.MERGE_FAILED;
  if (branches.some((branch) => branch.status === BranchStatus.MERGING))
    return BranchStatus.MERGING;
  return;
}
