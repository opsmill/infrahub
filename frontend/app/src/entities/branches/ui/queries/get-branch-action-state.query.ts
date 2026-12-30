import { queryOptions, useQuery } from "@tanstack/react-query";

import {
  type GetBranchActionStateParams,
  getBranchActionState,
} from "@/entities/branches/domain/use-cases/get-branch-action-state";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";

export function getBranchActionStateQueryOptions({
  branchName,
  workflow,
  state,
}: GetBranchActionStateParams) {
  return queryOptions({
    queryKey: branchesQueryKeys.actionState({ branchName, workflow, state }),
    queryFn: () => getBranchActionState({ branchName, workflow, state }),
  });
}

export function useGetBranchActionState(params: GetBranchActionStateParams) {
  return useQuery({
    ...getBranchActionStateQueryOptions(params),
    refetchInterval: 5000,
    refetchIntervalInBackground: true,
  });
}
