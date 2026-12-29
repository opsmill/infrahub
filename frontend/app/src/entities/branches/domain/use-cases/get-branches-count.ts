import { getBranchesCountFromApi } from "@/entities/branches/api/get-branches-count-from-api";
import {
  getBranchDateFilters,
  getCreatedByFilterValue,
  getNameFilterValue,
  getStatusFilterValue,
} from "@/entities/branches/domain/rules/branch-filters";
import type { Filter } from "@/entities/nodes/filters/domain/model/filter";

export type GetBranchesCountParams = {
  filters?: Filter[];
  deletingIds: string[];
};

/** Counts the branches the filters match, without those being deleted. */
export const getBranchesCount = async ({
  filters,
  deletingIds,
}: GetBranchesCountParams): Promise<number> => {
  const nameValue = getNameFilterValue(filters);
  const statusValue = getStatusFilterValue(filters);
  const createdById = getCreatedByFilterValue(filters);
  const dateFilters = getBranchDateFilters(filters);
  const { data, errors } = await getBranchesCountFromApi({
    nameValue,
    partialMatch: nameValue ? true : undefined,
    statusValue,
    createdById,
    ...dateFilters,
    deletingIds,
  });

  if (errors) {
    throw new Error(errors.map((e) => e.message).join("; "));
  }

  return (data?.InfrahubBranch?.count ?? 0) - (data?.deleting?.count ?? 0);
};
