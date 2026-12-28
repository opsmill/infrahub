import {
  matchRoutes,
  type NavigateFunction,
  type NavigateOptions,
  useNavigate,
} from "react-router";

import { QSP } from "@/shared/config/qsp";
import { buildHref } from "@/shared/routing/build-href";

// A merge can finish after the user switches branches.
export function buildNavigateToPage(navigate: NavigateFunction) {
  return (listPath: string, deletedBranchName?: string, options?: NavigateOptions) => {
    const params = new URLSearchParams(window.location.search);
    const branch = params.get(QSP.BRANCH);
    const path = buildHref(
      listPath,
      { [QSP.BRANCH]: branch, [QSP.DATETIME]: params.get(QSP.DATETIME) },
      {
        [QSP.BRANCH]: deletedBranchName && branch === deletedBranchName ? null : undefined,
      }
    );
    return navigate(path, { ...options, replace: true });
  };
}

export function buildClearBranchIfCurrent(navigate: NavigateFunction) {
  return (deletedBranchName?: string) => {
    if (!deletedBranchName) return;
    const params = new URLSearchParams(window.location.search);
    if (params.get(QSP.BRANCH) === deletedBranchName) {
      params.delete(QSP.BRANCH);
      return navigate(
        {
          pathname: window.location.pathname,
          search: params.toString(),
          hash: window.location.hash,
        },
        { replace: true }
      );
    }
  };
}

export function useNavigateAfterBranchRemoval() {
  const navigate = useNavigate();
  const navigateToPage = buildNavigateToPage(navigate);
  const clearBranchIfCurrent = buildClearBranchIfCurrent(navigate);

  function onBranchesDeleted(names: string[]) {
    const viewed = matchRoutes([{ path: "/branches/:name/*" }], window.location.pathname)?.[0]
      ?.params.name;
    const current = new URLSearchParams(window.location.search).get(QSP.BRANCH);
    const removed = current && names.includes(current) ? current : undefined;
    if (viewed && names.includes(viewed)) {
      return navigateToPage("/branches", removed);
    }
    return clearBranchIfCurrent(removed);
  }

  return { navigateToPage, clearBranchIfCurrent, onBranchesDeleted };
}
