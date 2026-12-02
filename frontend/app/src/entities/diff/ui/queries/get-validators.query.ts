import { queryOptions, useQuery } from "@tanstack/react-query";

import {
  type GetValidatorsParams,
  getValidators,
} from "@/entities/diff/domain/use-cases/get-validators";
import { proposedChangeValidatorsKeys } from "@/entities/diff/ui/queries/diff.query-keys";

// Background tasks write the results of the checks, so no mutation can refresh this list at the right time.
const VALIDATORS_STALE_TIME_MS = 0;

export function getValidatorsQueryOptions(params: GetValidatorsParams) {
  return queryOptions({
    queryKey: proposedChangeValidatorsKeys.allWithinProposedChange(params.proposedChangeId),
    queryFn: () => getValidators(params),
    staleTime: VALIDATORS_STALE_TIME_MS,
  });
}

export const useGetValidatorsQuery = (params: GetValidatorsParams) => {
  return useQuery(getValidatorsQueryOptions(params));
};
