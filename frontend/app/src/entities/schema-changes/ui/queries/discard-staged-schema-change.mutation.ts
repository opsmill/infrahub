import { useMutation, useQueryClient } from "@tanstack/react-query";

import { discardStagedSchemaChange } from "@/entities/schema-changes/domain/use-cases/discard-staged-schema-change";
import { getSchemaChangesQueryOptions } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";

interface UseDiscardStagedSchemaChangeParams {
  /** Runs first once the discard succeeded, even when the caller has unmounted since. */
  onDiscarded: () => void;
}

export function useDiscardStagedSchemaChange({ onDiscarded }: UseDiscardStagedSchemaChangeParams) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: discardStagedSchemaChange,
    onSuccess: async (_, { branchName, schemaChangeId }) => {
      // The page leaves the discarded schema change before the caches drop it, so it never reads it again by its ID.
      onDiscarded();
      queryClient.setQueryData(
        getSchemaChangesQueryOptions({ branchName, scope: "BRANCH" }).queryKey,
        (data) =>
          data
            ? {
                ...data,
                pages: data.pages.map((page) => ({
                  staged: page.staged?.id === schemaChangeId ? null : page.staged,
                  count: page.items.some(({ id }) => id === schemaChangeId)
                    ? page.count - 1
                    : page.count,
                  items: page.items.filter(({ id }) => id !== schemaChangeId),
                })),
              }
            : data
      );
      queryClient.setQueryData(schemaChangesQueryKeys.staged({ branchName }), null);
      queryClient.removeQueries({
        queryKey: schemaChangesQueryKeys.schemaChange({ branchName, schemaChangeId }),
      });
      await queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.branch(branchName) });
    },
  });
}
