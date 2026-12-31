import React from "react";
import { matchRoutes, type NavigateFunction, useNavigate } from "react-router";

import { QSP } from "@/shared/config/qsp";
import { buildHref } from "@/shared/routing/build-href";
import { SelectionNavigationContext } from "@/shared/routing/navigation";

// A merge can finish after the user switches branches.
export function buildNavigateToBranchList(navigate: NavigateFunction) {
  return (deletedBranchName?: string) => {
    const params = new URLSearchParams(window.location.search);
    const branch = params.get(QSP.BRANCH);
    const path = buildHref(
      "/branches",
      { [QSP.BRANCH]: branch, [QSP.DATETIME]: params.get(QSP.DATETIME) },
      {
        [QSP.BRANCH]: deletedBranchName && branch === deletedBranchName ? null : undefined,
      }
    );
    return navigate(path, { replace: true });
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
  const navigateToBranchList = buildNavigateToBranchList(navigate);
  const clearBranch = buildClearBranchIfCurrent(navigate);

  async function clearBranchIfCurrent(name?: string) {
    if (navigation?.isPending()) await navigation.waitForIdle();
    return clearBranch(name);
  }

  async function onBranchesDeleted(names: string[], isCurrent: () => boolean) {
    // Back or a branch switch can replace the redirect while the list loads.
    let previous: { href: string; key?: string } | undefined;
    while (true) {
      if (navigation?.isPending()) await navigation.waitForIdle();
      const { href, pathname, search } = window.location;
      const key = navigation?.getLocationKey();
      if (!isCurrent() || (previous?.href === href && previous.key === key)) return;
      previous = { href, key };

      const viewed = matchRoutes([{ path: "/branches/:name/*" }], pathname)?.[0]?.params.name;
      const current = new URLSearchParams(search).get(QSP.BRANCH);
      const removed = current && names.includes(current) ? current : undefined;
      if (viewed && names.includes(viewed)) {
        await navigateToBranchList(removed);
      } else if (removed) {
        await clearBranch(removed);
      } else {
        return;
      }
    }
  }

  return { clearBranchIfCurrent, onBranchesDeleted };
}
