import type { BranchListItem } from "@/entities/branches/domain/model/branch";

export function excludeBranches(
  branches: BranchListItem[],
  excludedNames: string[]
): BranchListItem[] {
  if (excludedNames.length === 0) return branches;

  return branches.filter(({ name }) => !excludedNames.includes(name));
}
