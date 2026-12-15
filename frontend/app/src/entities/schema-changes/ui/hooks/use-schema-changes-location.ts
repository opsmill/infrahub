import { useEffect, useState } from "react";

import { useSelectedSchemaChangeId } from "@/entities/schema-changes/ui/hooks/use-selected-schema-change-id";

/**
 * The selected schema change, kept in the URL. A selection belongs to one branch, so a switch to
 * another branch goes back to its newest schema change, unless the same navigation selected one of
 * that branch, as a link to a schema change of another branch does.
 */
export function useSchemaChangesLocation(branchName: string) {
  const [selectedId, setSelectedId] = useSelectedSchemaChangeId();
  const [located, setLocated] = useState({ branchName, selectedId });
  const isBranchSwitched = located.branchName !== branchName;
  const isSelectionLeftBehind =
    isBranchSwitched && selectedId !== null && selectedId === located.selectedId;

  if (!isBranchSwitched && located.selectedId !== selectedId) {
    setLocated({ branchName, selectedId });
  }

  useEffect(() => {
    if (!isBranchSwitched) return;
    setLocated({ branchName, selectedId: isSelectionLeftBehind ? null : selectedId });
    if (isSelectionLeftBehind) setSelectedId(null);
  }, [isBranchSwitched, isSelectionLeftBehind, branchName, selectedId, setSelectedId]);

  return {
    selectedId: isSelectionLeftBehind ? null : selectedId,
    setSelectedId,
    showNewest: () => setSelectedId(null),
  };
}
