import { useMutation, useMutationState, useQueryClient } from "@tanstack/react-query";

import { type RunCheckParams, runCheck } from "@/entities/diff/domain/use-cases/run-check";
import {
  proposedChangeValidatorsKeys,
  requestedRunsKeys,
  validatorDetailsKeys,
} from "@/entities/diff/ui/queries/diff.query-keys";

import { RUN_START_WINDOW_MS } from "./get-validators.query";
import { capturePreMergeRun } from "./pre-merge-run";

const RUN_CHECK_MUTATION_KEY = ["proposed-change", "run-check"] as const;

const isForProposedChange = (variables: unknown, proposedChangeId: string) =>
  typeof variables === "object" &&
  variables !== null &&
  "proposedChangeId" in variables &&
  variables.proposedChangeId === proposedChangeId;

export function useRunCheckMutation(sourceBranch?: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationKey: RUN_CHECK_MUTATION_KEY,
    onMutate: async ({ proposedChangeId, checkType }: RunCheckParams) => {
      if (sourceBranch && (checkType === "ALL" || checkType === "SCHEMA")) {
        return capturePreMergeRun(queryClient, proposedChangeId, sourceBranch);
      }
      return;
    },
    // Resolves with the time the backend accepted the run, from which the page waits for its validators.
    mutationFn: async (params: RunCheckParams) => {
      await runCheck(params);
      return Date.now();
    },
    onSuccess: (acceptedAt, { proposedChangeId }, previous) => {
      if (previous) {
        queryClient.setQueryData(requestedRunsKeys.preMerge(proposedChangeId), {
          ...previous,
          expiresAt: acceptedAt + RUN_START_WINDOW_MS,
        });
      }
      queryClient.invalidateQueries({
        queryKey: proposedChangeValidatorsKeys.allWithinProposedChange(proposedChangeId),
      });
      queryClient.invalidateQueries({ queryKey: validatorDetailsKeys.all });
    },
  });
}

/**
 * When the backend last accepted a run of the checks of this proposed change, read from the mutation cache, which
 * outlives the tab, so the checks still refresh after the engineer leaves the tab and comes back; 0 when none.
 */
export function useLastRunAcceptedAt(proposedChangeId: string) {
  const acceptedAt = useMutationState({
    filters: {
      mutationKey: RUN_CHECK_MUTATION_KEY,
      status: "success",
      predicate: ({ state }) => isForProposedChange(state.variables, proposedChangeId),
    },
    select: ({ state }) => (typeof state.data === "number" ? state.data : 0),
  });
  return Math.max(0, ...acceptedAt);
}
