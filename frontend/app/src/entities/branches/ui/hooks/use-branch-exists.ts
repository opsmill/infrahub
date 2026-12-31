import { useAtomValue } from "jotai";

import { branchesByNameAtom } from "@/entities/branches/ui/stores/listed-branches.atom";

export function useBranchExists(branchName?: string): boolean {
  const branches = useAtomValue(branchesByNameAtom);
  if (!branchName) return false;
  return branches.has(branchName);
}
