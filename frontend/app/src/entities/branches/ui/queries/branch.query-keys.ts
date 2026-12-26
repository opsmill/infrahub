import type { Filter } from "@/entities/nodes/filters/domain/model/filter";

export interface BranchActionStateKeyParams {
  branchName: string;
  workflow: ReadonlyArray<string>;
  state: ReadonlyArray<string>;
}

export const branchesQueryKeys = {
  all: ["branches"] as const,
  lists: () => [...branchesQueryKeys.all, "list"] as const,
  list: (params: { filters?: Filter[] }) => [...branchesQueryKeys.lists(), params] as const,
  count: (filters?: Filter[]) => [...branchesQueryKeys.all, "count", filters] as const,
  details: ({ branchName }: { branchName: string }) => [...branchesQueryKeys.all, branchName],
  actionState: (params: BranchActionStateKeyParams) =>
    [...branchesQueryKeys.all, "action-state", params] as const,
} as const;
