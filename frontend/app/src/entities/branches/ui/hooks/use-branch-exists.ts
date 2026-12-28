import { useAtomValue } from "jotai";

import { branchesByNameAtom } from "@/entities/branches/stores";

export function useBranchExists(branchName?: string): boolean {
  const branches = useAtomValue(branchesByNameAtom);
  if (!branchName) return false;
  return branches.has(branchName);
}
