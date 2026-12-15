import { useMutation, useMutationState, useQueryClient } from "@tanstack/react-query";

import { runCheck } from "@/entities/diff/domain/use-cases/run-check";
import {
  proposedChangeValidatorsKeys,
  validatorDetailsKeys,
} from "@/entities/diff/ui/queries/diff.query-keys";

const RUN_CHECK_MUTATION_KEY = ["proposed-change", "run-check"] as const;

const isForProposedChange = (variables: unknown, proposedChangeId: string) =>
  typeof variables === "object" &&
  variables !== null &&
  "proposedChangeId" in variables &&
  variables.proposedChangeId === proposedChangeId;

export function useRunCheckMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationKey: RUN_CHECK_MUTATION_KEY,
    mutationFn: runCheck,
    onSuccess: (_, { proposedChangeId }) => {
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
export function useLastRunRequestAt(proposedChangeId: string) {
  const requestedAt = useMutationState({
    filters: {
      mutationKey: RUN_CHECK_MUTATION_KEY,
      status: "success",
      predicate: ({ state }) => isForProposedChange(state.variables, proposedChangeId),
    },
    select: ({ state }) => state.submittedAt,
  });
  return Math.max(0, ...requestedAt);
}
