import { queryOptions, useQuery } from "@tanstack/react-query";

import { CHECKS_POLL_INTERVAL_MS, isValidatorRunning } from "@/entities/diff/domain/model/check";
import {
  type GetValidatorsParams,
  getValidators,
} from "@/entities/diff/domain/use-cases/get-validators";
import { proposedChangeValidatorsKeys } from "@/entities/diff/ui/queries/diff.query-keys";

export const useGetValidatorsQuery = (params: GetValidatorsParams) => {
  return useQuery(
    queryOptions({
      queryKey: proposedChangeValidatorsKeys.allWithinProposedChange(params.proposedChangeId),
      queryFn: () => getValidators(params),
      // The mutation that runs checks returns no task, so the list polls while a validator runs.
      refetchInterval: ({ state }) =>
        state.data?.some(isValidatorRunning) ? CHECKS_POLL_INTERVAL_MS : false,
    })
  );
};
