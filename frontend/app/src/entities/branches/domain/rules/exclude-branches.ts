import type { BranchListItem } from "@/entities/branches/domain/model/branch";

export function excludeBranches(
  branches: BranchListItem[],
  excludedIds: string[]
): BranchListItem[] {
  if (excludedIds.length === 0) return branches;

  return branches.filter(({ id }) => !excludedIds.includes(id));
}
