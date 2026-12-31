import React from "react";

import { UrlBranchContext } from "@/shared/routing/use-app-href";

import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import type { getActiveMergeStatus } from "@/entities/branches/domain/rules/get-active-merge-status";

type BranchContext = {
  currentBranch: BranchListItem;
  mergeProtection?: ReturnType<typeof getActiveMergeStatus>;
  setCurrentBranch: (branch: BranchListItem) => void;
};

export const BranchContext = React.createContext<BranchContext | null>(null);

interface CurrentBranchProviderProps {
  value: BranchContext;
  children?: React.ReactNode;
}

export function CurrentBranchProvider({ value, children }: CurrentBranchProviderProps) {
  const { currentBranch } = value;
  return (
    <BranchContext value={value}>
      <UrlBranchContext value={currentBranch.is_default ? null : currentBranch.name}>
        {children}
      </UrlBranchContext>
    </BranchContext>
  );
}
