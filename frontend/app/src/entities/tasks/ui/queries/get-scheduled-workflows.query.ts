import { queryOptions, useQuery } from "@tanstack/react-query";

import { getScheduledWorkflows } from "@/entities/tasks/domain/use-cases/get-scheduled-workflows";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

export function getScheduledWorkflowsQueryOptions() {
  return queryOptions({
    queryKey: tasksQueryKeys.scheduledWorkflows(),
    queryFn: () => getScheduledWorkflows(),
  });
}

export function useGetScheduledWorkflows() {
  return useQuery(getScheduledWorkflowsQueryOptions());
}
