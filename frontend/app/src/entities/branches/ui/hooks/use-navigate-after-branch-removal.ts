import React from "react";
import {
  matchRoutes,
  type NavigateFunction,
  type NavigateOptions,
  useNavigate,
} from "react-router";

import { QSP } from "@/shared/config/qsp";
import { buildHref } from "@/shared/routing/build-href";
import { SelectionNavigationContext } from "@/shared/routing/navigation";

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
  const navigation = React.use(SelectionNavigationContext);
  const navigate = useNavigate();
  const navigateToPage = buildNavigateToPage(navigate);
  const clearBranch = buildClearBranchIfCurrent(navigate);

  async function clearBranchIfCurrent(name?: string) {
    if (navigation?.isPending()) await navigation.waitForIdle();
    return clearBranch(name);
  }

  async function onBranchesDeleted(names: string[], isCurrent: () => boolean) {
    // The address bar still points at the old page while a lazy route loads.
    if (navigation?.isPending()) await navigation.waitForIdle();
    if (!isCurrent()) return;
    const viewed = matchRoutes([{ path: "/branches/:name/*" }], window.location.pathname)?.[0]
      ?.params.name;
    const current = new URLSearchParams(window.location.search).get(QSP.BRANCH);
    const removed = current && names.includes(current) ? current : undefined;
    if (viewed && names.includes(viewed)) {
      await navigateToPage("/branches", removed);
    } else {
      await clearBranch(removed);
    }
    if (navigation?.isPending()) await navigation.waitForIdle();
  }

  return { clearBranchIfCurrent, onBranchesDeleted };
}
