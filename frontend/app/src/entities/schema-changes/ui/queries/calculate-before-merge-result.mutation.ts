import { useMutation, useQueryClient } from "@tanstack/react-query";

import { calculateBeforeMergeResult } from "@/entities/schema-changes/domain/use-cases/calculate-before-merge-result";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";

export function useCalculateBeforeMergeResult() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: calculateBeforeMergeResult,
    // A request that fails can still replace the stored result with a failed one.
    onSettled: (_data, _error, { branchName }) =>
      Promise.all([
        queryClient.invalidateQueries({
          queryKey: schemaChangesQueryKeys.beforeMerge({ branchName }),
        }),
        queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.staged({ branchName }) }),
      ]),
  });
}
