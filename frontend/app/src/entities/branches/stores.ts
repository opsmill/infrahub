import { atom } from "jotai";

import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { excludeBranches } from "@/entities/branches/domain/rules/exclude-branches";

const loadedBranchesState = atom<BranchListItem[]>([]);

/** Names the server accepted to delete. It keeps listing them until their deletion task starts. */
export const deletingBranchNamesState = atom<string[]>([]);

export const branchesState = atom(
  (get) => excludeBranches(get(loadedBranchesState), get(deletingBranchNamesState)),
  (_get, set, branches: BranchListItem[]) => set(loadedBranchesState, branches)
);
