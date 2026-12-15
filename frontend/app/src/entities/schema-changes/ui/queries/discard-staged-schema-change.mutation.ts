import { useMutation, useQueryClient } from "@tanstack/react-query";

import { discardStagedSchemaChange } from "@/entities/schema-changes/domain/use-cases/discard-staged-schema-change";
import { getSchemaChangesQueryOptions } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";

export function useDiscardStagedSchemaChange() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: discardStagedSchemaChange,
    onSuccess: async (_, { branchName, schemaChangeId }) => {
      // The history drops the discarded schema change first, so the page never reads it again by its ID.
      queryClient.setQueryData(getSchemaChangesQueryOptions({ branchName }).queryKey, (data) =>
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
      await queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.all });
    },
  });
}
