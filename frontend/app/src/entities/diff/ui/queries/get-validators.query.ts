import { queryOptions, useQuery } from "@tanstack/react-query";

import { isValidatorRunning } from "@/entities/diff/domain/model/check";
import {
  type GetValidatorsParams,
  getValidators,
} from "@/entities/diff/domain/use-cases/get-validators";
import { proposedChangeValidatorsKeys } from "@/entities/diff/ui/queries/diff.query-keys";

/** How often the checks refetch while a validator is queued or in progress. */
export const CHECKS_POLL_INTERVAL_MS = 5000;
/** How long a request may take to queue its validators before the page stops waiting for them. */
export const RUN_START_WINDOW_MS = 60_000;
const FAST_POLL_INTERVAL_MS = 1000;
const FAST_POLL_WINDOW_MS = 15_000;

/**
 * The mutation that runs checks returns before the backend queues the validators, so the list polls every second
 * right after a request, then every 5 seconds until the window ends or while a validator runs.
 */
export const validatorsPollInterval = ({
  sinceRequest,
  isRunning,
}: {
  sinceRequest: number;
  isRunning: boolean;
}) => {
  if (sinceRequest < FAST_POLL_WINDOW_MS) return FAST_POLL_INTERVAL_MS;
  if (sinceRequest < RUN_START_WINDOW_MS || isRunning) return CHECKS_POLL_INTERVAL_MS;
  return false;
};

export const useGetValidatorsQuery = (
  params: GetValidatorsParams,
  { poll = false, lastRequestAt = 0 }: { poll?: boolean; lastRequestAt?: number } = {}
) => {
  return useQuery(
    queryOptions({
      queryKey: proposedChangeValidatorsKeys.allWithinProposedChange(params.proposedChangeId),
      queryFn: () => getValidators(params),
      refetchInterval: ({ state }) =>
        poll &&
        validatorsPollInterval({
          sinceRequest: Date.now() - lastRequestAt,
          isRunning: !!state.data?.some(isValidatorRunning),
        }),
    })
  );
};
