import { useMutation, useQueryClient } from "@tanstack/react-query";

import { calculateStagedSchemaChangeImpact } from "@/entities/schema-changes/domain/use-cases/calculate-staged-schema-change-impact";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";

export function useCalculateStagedSchemaChangeImpact() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: calculateStagedSchemaChangeImpact,
    onSettled: (_data, _error, { branchName }) =>
      queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.branch(branchName) }),
  });
}
