import type { NavigateFunction, NavigateOptions } from "react-router";
import { useNavigate } from "react-router";

import { constructPath, getCurrentQsp } from "@/shared/api/rest/fetch";
import { QSP } from "@/shared/config/qsp";

import { getBranchDetailsUrl } from "@/entities/branches/ui/routing/branch-urls";

export function buildNavigateToPage(navigate: NavigateFunction) {
  return (listPath: string, deletedBranchName?: string, options?: NavigateOptions) => {
    const currentBranch = getCurrentQsp().get(QSP.BRANCH);
    const path =
      deletedBranchName && currentBranch === deletedBranchName
        ? constructPath(listPath, [{ name: QSP.BRANCH, exclude: true }])
        : constructPath(listPath);

    // replace, not push: Back would otherwise land on a page of the removed branch.
    return navigate(path, { ...options, replace: true });
  };
}

export function buildClearBranchIfCurrent(navigate: NavigateFunction) {
  return (deletedBranchName?: string) => {
    const currentBranch = getCurrentQsp().get(QSP.BRANCH);
    if (deletedBranchName && currentBranch === deletedBranchName) {
      const path = constructPath(window.location.pathname, [{ name: QSP.BRANCH, exclude: true }]);
      return navigate(path, { replace: true });
    }
  };
}

function isBranchPageOpen(branchName: string) {
  const [branchPagePath] = getBranchDetailsUrl(branchName).split("?");
  const { pathname } = window.location;

  return pathname === branchPagePath || pathname.startsWith(`${branchPagePath}/`);
}

export function buildLeaveDeletedBranch(navigate: NavigateFunction) {
  const navigateToPage = buildNavigateToPage(navigate);
  const clearBranchIfCurrent = buildClearBranchIfCurrent(navigate);

  return (deletedBranchName: string) =>
    isBranchPageOpen(deletedBranchName)
      ? navigateToPage("/branches", deletedBranchName)
      : clearBranchIfCurrent(deletedBranchName);
}

export function useNavigateAfterBranchRemoval() {
  const navigate = useNavigate();

  return {
    /** Navigate to a different page, stripping the branch QSP if the deleted branch was active. */
    navigateToPage: buildNavigateToPage(navigate),
    /** Clear the branch QSP on the current page if the deleted branch is the active one. No navigation. */
    clearBranchIfCurrent: buildClearBranchIfCurrent(navigate),
    /** Open the branch list from a page of the deleted branch. Any other page stays open, without the branch QSP. */
    leaveDeletedBranch: buildLeaveDeletedBranch(navigate),
  };
}
