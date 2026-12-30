import { useMutation, useQueryClient } from "@tanstack/react-query";

import { discardStagedSchemaChange } from "@/entities/schema-changes/domain/use-cases/discard-staged-schema-change";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";

interface UseDiscardStagedSchemaChangeParams {
  /** Runs first once the discard succeeded, even when the caller has unmounted since. */
  onDiscarded: () => void;
}

export function useDiscardStagedSchemaChange({ onDiscarded }: UseDiscardStagedSchemaChangeParams) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: discardStagedSchemaChange,
    onError: (_, location) =>
      queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.staged(location) }),
    onSuccess: async (_, { branchName, schemaChangeId }) => {
      onDiscarded();
      queryClient.setQueryData(schemaChangesQueryKeys.staged({ branchName }), null);
      queryClient.removeQueries({
        queryKey: schemaChangesQueryKeys.schemaChange({ branchName, schemaChangeId }),
      });
      await queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.branch(branchName) });
    },
  });
}
