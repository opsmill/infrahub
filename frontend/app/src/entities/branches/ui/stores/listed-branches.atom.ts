import { atom } from "jotai";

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
