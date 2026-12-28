import type { PaginationParams } from "@/shared/api/types";
import { store } from "@/shared/stores";

import {
  type InfrahubBranchResponse,
  mapToBranchListItem,
} from "@/entities/branches/api/branch.mappers";
import { getBranchesFromApi } from "@/entities/branches/api/get-branches-from-api";
import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import {
  getBranchDateFilters,
  getCreatedByFilterValue,
  getNameFilterValue,
  getStatusFilterValue,
} from "@/entities/branches/domain/rules/branch-filters";
import { branchesState } from "@/entities/branches/stores";
import type { Filter } from "@/entities/nodes/filters/domain/model/filter";

export type GetBranchesParams = PaginationParams & {
  filters?: Filter[];
};

export type GetBranchesResult = Array<BranchListItem>;

export type GetBranches = (params?: GetBranchesParams) => Promise<GetBranchesResult>;

// Paginated fetch for branches list view
export const getBranches: GetBranches = async (params = {}) => {
  const nameValue = getNameFilterValue(params.filters);
  const statusValue = getStatusFilterValue(params.filters);
  const createdById = getCreatedByFilterValue(params.filters);
  const dateFilters = getBranchDateFilters(params.filters);
  const { data, errors } = await getBranchesFromApi({
    limit: params.limit,
    offset: params.offset,
    nameValue,
    partialMatch: nameValue ? true : undefined,
    statusValue,
    createdById,
    ...dateFilters,
  });

  if (errors) {
    throw new Error(errors.map((e) => e.message).join("; "));
  }

  const response = data as InfrahubBranchResponse;
  const branches = response?.InfrahubBranch?.edges.map((edge) => mapToBranchListItem(edge)) ?? [];

  return branches;
};

// Fetch all branches without pagination (for branch selector and provider)
export const fetchAllBranches = async (): Promise<GetBranchesResult> => {
  const { data, errors } = await getBranchesFromApi({ limit: null });

  if (errors) {
    throw new Error(errors.map((e) => e.message).join("; "));
  }

  const response = data as InfrahubBranchResponse;
  return (
    response?.InfrahubBranch?.edges.map(({ node, node_metadata }) =>
      mapToBranchListItem({ node, node_metadata })
    ) ?? []
  );
};

export const getAllBranches = async (): Promise<GetBranchesResult> => {
  const branches = await fetchAllBranches();
  store.set(branchesState, branches);

  return branches;
};
