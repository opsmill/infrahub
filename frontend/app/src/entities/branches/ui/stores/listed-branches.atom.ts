import { atom } from "jotai";

import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { excludeBranches } from "@/entities/branches/domain/rules/exclude-branches";
import { branchesState } from "@/entities/branches/stores";

/**
 * Branches the server accepted to delete and keeps listing until their deletion task starts.
 * Held by id, because a new branch can take the name of a deleted one.
 */
export const deletingBranchIdsState = atom<string[]>([]);

/** Every branch the server lists, without those being deleted. */
export const listedBranchesState = atom((get) =>
  excludeBranches(get(branchesState), get(deletingBranchIdsState))
);

export function indexBranches(branches: BranchListItem[]) {
  return new Map(branches.map((branch) => [branch.name, branch]));
}

export const branchesByNameAtom = atom((get) => indexBranches(get(listedBranchesState)));

export const defaultBranchNameAtom = atom(
  (get) => get(listedBranchesState).find((branch) => branch.is_default)?.name
);
