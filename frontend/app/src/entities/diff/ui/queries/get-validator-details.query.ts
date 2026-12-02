import { keepPreviousData, queryOptions, useQuery } from "@tanstack/react-query";

import { CHECKS_POLL_INTERVAL_MS } from "@/entities/diff/domain/model/check";
import {
  type GetValidatorDetailsParams,
  getValidatorDetails,
} from "@/entities/diff/domain/use-cases/get-validator-details";
import { validatorDetailsKeys } from "@/entities/diff/ui/queries/diff.query-keys";

export function getValidatorDetailsQueryOptions(params: GetValidatorDetailsParams) {
  return queryOptions({
    queryKey: validatorDetailsKeys.detail({
      validatorId: params.ids?.[0] ?? "",
      checksOffset: params.checksOffset ?? undefined,
      checksLimit: params.checksLimit ?? undefined,
      checkIds: params.checkIds ?? undefined,
    }),
    queryFn: () => getValidatorDetails(params),
  });
}

export function useGetValidatorDetails(
  params: GetValidatorDetailsParams,
  { isRunning = false }: { isRunning?: boolean } = {}
) {
  return useQuery({
    ...getValidatorDetailsQueryOptions(params),
    refetchInterval: isRunning ? CHECKS_POLL_INTERVAL_MS : false,
    placeholderData: keepPreviousData,
  });
}
