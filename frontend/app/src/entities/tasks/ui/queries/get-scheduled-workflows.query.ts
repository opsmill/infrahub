import { queryOptions, useQuery } from "@tanstack/react-query";

import { getScheduledWorkflows } from "@/entities/tasks/domain/use-cases/get-scheduled-workflows";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

// Each summary makes several task manager calls per flow, and its window moves only once a minute.
export const SCHEDULED_WORKFLOWS_STALE_TIME_MS = 60_000;

export function getScheduledWorkflowsQueryOptions() {
  return queryOptions({
    queryKey: tasksQueryKeys.scheduledWorkflows(),
    queryFn: () => getScheduledWorkflows({ silenceErrors: true }),
    staleTime: SCHEDULED_WORKFLOWS_STALE_TIME_MS,
  });
}

export function useGetScheduledWorkflows() {
  return useQuery(getScheduledWorkflowsQueryOptions());
}
