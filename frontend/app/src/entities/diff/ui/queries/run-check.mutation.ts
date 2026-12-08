import { useMutation, useQueryClient } from "@tanstack/react-query";

import { runCheck } from "@/entities/diff/domain/use-cases/run-check";
import {
  proposedChangeValidatorsKeys,
  validatorDetailsKeys,
} from "@/entities/diff/ui/queries/diff.query-keys";

export function useRunCheckMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: runCheck,
    onSuccess: (_, { proposedChangeId }) => {
      queryClient.invalidateQueries({
        queryKey: proposedChangeValidatorsKeys.allWithinProposedChange(proposedChangeId),
      });
      queryClient.invalidateQueries({ queryKey: validatorDetailsKeys.all });
    },
  });
}
