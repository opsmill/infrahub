import { useIsMutating, useMutation, useQueryClient } from "@tanstack/react-query";

import { invalidateSchemaQueries } from "@/entities/schema/ui/queries/invalidate-schema-queries";
import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import {
  getApplySteps,
  getStagedStateOf,
} from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { applyStagedSchemaChange } from "@/entities/schema-changes/domain/use-cases/apply-staged-schema-change";
import { TASK_FINAL_STATES, TASK_STATE_COMPLETED } from "@/entities/tasks/domain/model/task";
import { getTaskDetailsTitleQueryOptions } from "@/entities/tasks/ui/queries/get-task-details-title.query";
import { waitForTaskEnd } from "@/entities/tasks/ui/queries/is-task-finished.query";

import type { SchemaChangeQueryParams } from "./get-schema-change.query";
import { schemaChangesQueryKeys } from "./schema-change.query-keys";

export function useApplyStagedSchemaChange(
  location: SchemaChangeQueryParams,
  onSubmitted: (taskId: string | null) => void,
  onUnsuccessful: (taskId: string, failed: boolean, stoppedRunId?: string) => void
) {
  const mutationKey = [...schemaChangesQueryKeys.schemaChange(location), "apply"];
  const isApplying = useIsMutating({ mutationKey }) > 0;
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationKey,
    mutationFn: applyStagedSchemaChange,
    onSuccess: async (taskId, submitted) => {
      onSubmitted(taskId);
      if (taskId) {
        queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.detail(submitted) });
        if (!(await waitForTaskEnd(queryClient, taskId))) return;
      }
      invalidateSchemaQueries(queryClient);
      await queryClient.invalidateQueries({
        queryKey: schemaChangesQueryKeys.branch(submitted.branchName),
      });
      if (!taskId) return;
      const task = await queryClient
        .fetchQuery({
          ...getTaskDetailsTitleQueryOptions({ ids: [taskId] }),
          staleTime: 0,
        })
        .catch(() => null);
      if (task?.state !== TASK_STATE_COMPLETED) {
        const failed = !!task?.state && TASK_FINAL_STATES.some((state) => state === task.state);
        const detail = queryClient.getQueryState<SchemaChangeDetail>(
          schemaChangesQueryKeys.detail(submitted)
        );
        const stoppedRunId =
          failed &&
          detail?.status === "success" &&
          detail.data &&
          getStagedStateOf(detail.data) === "APPLYING"
            ? getApplySteps(detail.data).at(-1)?.id
            : undefined;
        onUnsuccessful(taskId, failed, stoppedRunId);
      }
    },
    onError: (_, location) =>
      queryClient.invalidateQueries({ queryKey: schemaChangesQueryKeys.staged(location) }),
  });
  return { mutate: mutation.mutate, isApplying };
}
