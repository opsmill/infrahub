import { useIsMutating, useMutation, useQueryClient } from "@tanstack/react-query";

import { invalidateSchemaQueries } from "@/entities/schema/ui/queries/invalidate-schema-queries";
import { applyStagedSchemaChange } from "@/entities/schema-changes/domain/use-cases/apply-staged-schema-change";
import { waitForTaskEnd } from "@/entities/tasks/ui/queries/is-task-finished.query";

import type { SchemaChangeQueryParams } from "./get-schema-change.query";
import { schemaChangesQueryKeys } from "./schema-change.query-keys";

export function useApplyStagedSchemaChange(
  location: SchemaChangeQueryParams,
  onSubmitted: () => void
) {
  const mutationKey = [...schemaChangesQueryKeys.schemaChange(location), "apply"];
  const isApplying = useIsMutating({ mutationKey }) > 0;
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationKey,
    mutationFn: applyStagedSchemaChange,
    onSuccess: async (taskId, submitted) => {
      onSubmitted();
      if (taskId) {
        queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.detail(submitted) });
        if (!(await waitForTaskEnd(queryClient, taskId))) return;
      }
      invalidateSchemaQueries(queryClient);
      await queryClient.invalidateQueries({
        queryKey: schemaChangesQueryKeys.branch(submitted.branchName),
      });
    },
    onError: (_, location) =>
      queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.staged(location) }),
  });
  return { mutate: mutation.mutate, isApplying };
}
