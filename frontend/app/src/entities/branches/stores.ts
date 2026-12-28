import { atom } from "jotai";

import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { excludeBranches } from "@/entities/branches/domain/rules/exclude-branches";

const loadedBranchesState = atom<BranchListItem[]>([]);

/**
 * Branches the server accepted to delete and keeps listing until their deletion task starts.
 * Held by id, because a new branch can take the name of a deleted one.
 */
export const deletingBranchIdsState = atom<string[]>([]);

export const branchesState = atom(
  (get) => excludeBranches(get(loadedBranchesState), get(deletingBranchIdsState)),
  (_get, set, branches: BranchListItem[]) => set(loadedBranchesState, branches)
);
