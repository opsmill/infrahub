import { BranchStatus } from "@/shared/api/graphql/generated/types";

export function canStartMergeCheck(status: BranchStatus | undefined) {
  return (
    status === BranchStatus.OPEN ||
    status === BranchStatus.NEED_REBASE ||
    status === BranchStatus.NEED_UPGRADE_REBASE
  );
}
