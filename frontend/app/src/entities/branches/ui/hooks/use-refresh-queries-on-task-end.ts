import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import React from "react";

import { refreshQueriesAfterTask } from "@/entities/branches/ui/queries/refresh-queries-after-task";
import { waitForTaskEnd } from "@/entities/tasks/ui/queries/is-task-finished.query";

const watchedTasks = new WeakMap<QueryClient, Set<string>>();

async function refreshQueriesWhenTaskEnds(queryClient: QueryClient, taskId: string) {
  const watched = watchedTasks.get(queryClient) ?? new Set<string>();
  watchedTasks.set(queryClient, watched);
  if (watched.has(taskId)) return;
  watched.add(taskId);

  if (!(await waitForTaskEnd(queryClient, taskId))) return;
  await refreshQueriesAfterTask(queryClient, taskId);
}

// invalidation-at-callsite: the end of a rebase task, not a mutation, makes every query read from the branch stale.
/** Refreshes every query once when the task ends, also when the user has left the page that started it. */
export function useRefreshQueriesOnTaskEnd(taskId: string | null) {
  const queryClient = useQueryClient();

  React.useEffect(() => {
    if (taskId) refreshQueriesWhenTaskEnds(queryClient, taskId);
  }, [queryClient, taskId]);
}
