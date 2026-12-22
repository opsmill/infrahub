import { useMutation, useQueryClient } from "@tanstack/react-query";

import { applyStagedSchemaChange } from "@/entities/schema-changes/domain/use-cases/apply-staged-schema-change";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";

export function useApplyStagedSchemaChange() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: applyStagedSchemaChange,
    onSuccess: (_, { branchName }) =>
      queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.branch(branchName) }),
  });
}
