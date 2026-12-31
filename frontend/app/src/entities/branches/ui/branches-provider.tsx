import React from "react";
import { Navigate } from "react-router";
import { toast } from "react-toastify";

import { isErrorNotToastedByClient } from "@/shared/api/graphql/error-handling";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { InfrahubLoading } from "@/shared/components/loading/infrahub-loading";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { QSP } from "@/shared/config/qsp";
import { useSelectionQuery } from "@/shared/routing/navigation";

import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { findSelectedBranch } from "@/entities/branches/domain/rules/find-selected-branch";
import { getActiveMergeStatus } from "@/entities/branches/domain/rules/get-active-merge-status";
import {
  BranchContext,
  CurrentBranchProvider,
} from "@/entities/branches/ui/current-branch-provider";
import { useConfirmBranchIsGone } from "@/entities/branches/ui/hooks/use-confirm-branch-is-gone";
import { useGetBranches } from "@/entities/branches/ui/queries/get-branches.query";
import { SourceBranchesProvider } from "@/entities/branches/ui/queries/source-branch.query";

export function useCurrentBranch() {
  const context = React.use(BranchContext);
  if (!context) {
    throw new Error("useCurrentBranch must be used within a BranchesProvider.");
  }

  return context;
}

export const BranchesProvider = ({ children }: { children?: React.ReactNode }) => {
  const { data: branches, isPending, error } = useGetBranches({ watchMerge: true });
  const [branchInQueryString, setBranchInQueryString] = useSelectionQuery(QSP.BRANCH);

  const currentBranch = branches ? findSelectedBranch(branches, branchInQueryString) : null;

  const { goneBranchName, isDefaultBranchGone } = useConfirmBranchIsGone({
    branchName: branchInQueryString,
  });

  React.useEffect(() => {
    if (goneBranchName === null) return;

    toast(
      <Alert
        type={ALERT_TYPES.ERROR}
        message={
          <>
            Branch <b>{goneBranchName}</b> not found, you have been redirected to the default
            branch.
          </>
        }
      />
    );
  }, [goneBranchName]);

  const reloadErrorMessage =
    error && currentBranch && isErrorNotToastedByClient(error) ? error.message : null;

  React.useEffect(() => {
    if (reloadErrorMessage === null) return;

    toast(
      <Alert
        type={ALERT_TYPES.ERROR}
        message={`The branch list could not be reloaded. ${reloadErrorMessage}`}
      />,
      { toastId: "alert-branch-list-reload" }
    );
  }, [reloadErrorMessage]);

  // The branch QSP is the source of truth: the default branch is represented by its absence
  const setCurrentBranch = (branch: BranchListItem) => {
    setBranchInQueryString(branch.is_default ? null : branch.name);
  };

  if (isDefaultBranchGone) {
    return (
      <ErrorScreen message="The default branch is missing from this deployment. Contact your administrator." />
    );
  }

  if (goneBranchName !== null) {
    // replace, not push: Back must not land on the gone-branch URL and bounce here forever
    // biome-ignore lint/plugin: Clear the missing branch and start on the default branch.
    return <Navigate to="/" replace />;
  }

  if (isPending) {
    return <InfrahubLoading>Loading branches...</InfrahubLoading>;
  }

  if (error && !currentBranch) {
    return <ErrorScreen message={error.message} />;
  }

  if (!currentBranch) {
    return <InfrahubLoading>Loading branches...</InfrahubLoading>;
  }

  const mergeProtection =
    currentBranch.is_default && branches ? getActiveMergeStatus(branches) : undefined;
  return (
    <SourceBranchesProvider>
      <CurrentBranchProvider value={{ currentBranch, setCurrentBranch, mergeProtection }}>
        {children}
      </CurrentBranchProvider>
    </SourceBranchesProvider>
  );
};
