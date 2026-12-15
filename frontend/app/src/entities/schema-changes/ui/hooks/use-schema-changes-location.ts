import { useEffect, useState } from "react";

import { useSelectedSchemaChangeId } from "@/entities/schema-changes/ui/hooks/use-selected-schema-change-id";

/**
 * The selected schema change, kept in the URL. A selection belongs to one branch, so a switch to
 * another branch goes back to its newest schema change.
 */
export function useSchemaChangesLocation(branchName: string) {
  const [selectedId, setSelectedId] = useSelectedSchemaChangeId();
  const [locatedBranch, setLocatedBranch] = useState(branchName);
  const isBranchSwitched = locatedBranch !== branchName;

  useEffect(() => {
    if (!isBranchSwitched) return;
    setLocatedBranch(branchName);
    setSelectedId(null);
  }, [isBranchSwitched, branchName, setSelectedId]);

  return {
    selectedId: isBranchSwitched ? null : selectedId,
    setSelectedId,
    showNewest: () => setSelectedId(null),
  };
}
