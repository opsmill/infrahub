import { queryOptions, useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import { isValidatorRunning } from "@/entities/diff/domain/rules/check";
import {
  type GetValidatorsParams,
  getValidators,
} from "@/entities/diff/domain/use-cases/get-validators";
import { proposedChangeValidatorsKeys } from "@/entities/diff/ui/queries/diff.query-keys";

/** How often the checks refetch while a validator is queued or in progress. */
export const CHECKS_POLL_INTERVAL_MS = 5000;
/** A pipeline updates the branch diff before it queues its validators, which can take most of a minute. */
export const RUN_START_WINDOW_MS = 120_000;
const FAST_POLL_INTERVAL_MS = 1000;
const FAST_POLL_WINDOW_MS = 15_000;

/**
 * The mutation that runs checks returns before the backend queues the validators, so the list polls fast after it
 * until a validator runs.
 */
export const validatorsPollInterval = ({
  sinceRequest,
  isRunning,
}: {
  sinceRequest: number;
  isRunning: boolean;
}) => {
  if (sinceRequest < FAST_POLL_WINDOW_MS && !isRunning) return FAST_POLL_INTERVAL_MS;
  if (sinceRequest < RUN_START_WINDOW_MS || isRunning) return CHECKS_POLL_INTERVAL_MS;
  return false;
};

export const getValidatorsQueryOptions = ({ proposedChangeId }: GetValidatorsParams) =>
  queryOptions({
    queryKey: proposedChangeValidatorsKeys.allWithinProposedChange(proposedChangeId),
    queryFn: () => getValidators({ proposedChangeId }),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
  });

export const useGetValidatorsQuery = (params: GetValidatorsParams) =>
  useQuery(getValidatorsQueryOptions(params));

/** The interval applies to this observer only, and every observer of the key receives the refreshed list. */
export const useGetLiveValidatorsQuery = (params: GetValidatorsParams, lastRequestAt: number) =>
  useQuery({
    ...getValidatorsQueryOptions(params),
    refetchInterval: ({ state }) =>
      validatorsPollInterval({
        sinceRequest: Date.now() - lastRequestAt,
        isRunning: !!state.data?.some(isValidatorRunning),
      }),
  });
