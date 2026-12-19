import type { overrideQueryParams } from "@/shared/api/rest/fetch";
import { QSP } from "@/shared/config/qsp";

import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";

/** The branch parameter of a link to a branch's page: the default branch is the one without it. */
export function useBranchQueryParam(branchName: string): overrideQueryParams;
export function useBranchQueryParam(branchName?: string): overrideQueryParams | undefined;
export function useBranchQueryParam(branchName?: string): overrideQueryParams | undefined {
  const defaultBranch = useDefaultBranch();

  if (!branchName) return undefined;
  return branchName === defaultBranch?.name
    ? { name: QSP.BRANCH, exclude: true }
    : { name: QSP.BRANCH, value: branchName };
}
