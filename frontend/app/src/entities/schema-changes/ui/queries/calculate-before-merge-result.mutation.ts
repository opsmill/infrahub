import { useMutation, useQueryClient } from "@tanstack/react-query";

import { calculateBeforeMergeResult } from "@/entities/schema-changes/domain/use-cases/calculate-before-merge-result";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";

export function useCalculateBeforeMergeResult() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: calculateBeforeMergeResult,
    onSuccess: (_data, { branch }) =>
      queryClient.invalidateQueries({
        queryKey: schemaChangesQueryKeys.beforeMerge({ branchName: branch }),
      }),
  });
}
