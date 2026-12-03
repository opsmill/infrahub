import { keepPreviousData, queryOptions, useQuery } from "@tanstack/react-query";

import {
  type GetValidatorDetailsParams,
  getValidatorDetails,
} from "@/entities/diff/domain/use-cases/get-validator-details";
import { validatorDetailsKeys } from "@/entities/diff/ui/queries/diff.query-keys";
import { CHECKS_POLL_INTERVAL_MS } from "@/entities/diff/ui/queries/get-validators.query";

/** `revision` changes when the validator finishes a run, so the checks are fetched once more after the last poll. */
export function getValidatorDetailsQueryOptions(params: GetValidatorDetailsParams, revision = "") {
  return queryOptions({
    queryKey: validatorDetailsKeys.detail({
      validatorId: params.ids?.[0] ?? "",
      checksOffset: params.checksOffset ?? undefined,
      checksLimit: params.checksLimit ?? undefined,
      checkIds: params.checkIds ?? undefined,
      revision,
    }),
    queryFn: () => getValidatorDetails(params),
  });
}

export function useGetValidatorDetails(
  params: GetValidatorDetailsParams,
  { isRunning = false, revision = "" }: { isRunning?: boolean; revision?: string } = {}
) {
  return useQuery({
    ...getValidatorDetailsQueryOptions(params, revision),
    refetchInterval: isRunning ? CHECKS_POLL_INTERVAL_MS : false,
    placeholderData: keepPreviousData,
  });
}
