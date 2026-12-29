import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import {
  type GetBranchesCountParams,
  getBranchesCount,
} from "@/entities/branches/domain/use-cases/get-branches-count";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import { deletingBranchIdsState } from "@/entities/branches/ui/stores/listed-branches.atom";
import type { Filter } from "@/entities/nodes/filters/domain/model/filter";

// Count query for branches list header badge
export function getBranchesCountQueryOptions(params: GetBranchesCountParams) {
  return queryOptions({
    queryKey: branchesQueryKeys.count(params),
    queryFn: () => getBranchesCount(params),
  });
}

export function useGetBranchesCount(filters?: Filter[]) {
  const deletingIds = useAtomValue(deletingBranchIdsState);

  return useQuery(getBranchesCountQueryOptions({ filters, deletingIds }));
}
