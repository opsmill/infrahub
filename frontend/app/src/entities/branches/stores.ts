import { atom } from "jotai";

import type { BranchListItem } from "@/entities/branches/domain/model/branch";

export const branchesState = atom<BranchListItem[]>([]);

export const branchesByNameAtom = atom(
  (get) => new Map(get(branchesState).map((branch) => [branch.name, branch]))
);
