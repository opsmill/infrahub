import { useAtomValue } from "jotai";

import { listedBranchesState } from "@/entities/branches/ui/stores/listed-branches.atom";

export function useBranchExists(branchName?: string): boolean {
  const branches = useAtomValue(listedBranchesState);
  if (!branchName) return false;
  return branches.some((b) => b.name === branchName);
}
