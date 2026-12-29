import { hashKey, type QueryClient, useQueryClient } from "@tanstack/react-query";
import React from "react";
import { useLocation, useNavigate } from "react-router";

import { invalidateQueriesExceptSchemaLoad } from "@/entities/schema/ui/queries/invalidate-queries-except-schema-load";
import {
  isTaskFinishedQueryOptions,
  waitForTaskEnd,
} from "@/entities/tasks/ui/queries/is-task-finished.query";

const watchedTasks = new WeakMap<QueryClient, Set<string>>();

async function refreshQueriesWhenTaskEnds(queryClient: QueryClient, taskId: string) {
  const watched = watchedTasks.get(queryClient) ?? new Set<string>();
  watchedTasks.set(queryClient, watched);
  if (watched.has(taskId)) return;
  watched.add(taskId);

  if (!(await waitForTaskEnd(queryClient, taskId))) return;
  const taskFinishedQueryHash = hashKey(isTaskFinishedQueryOptions({ taskId }).queryKey);
  // The finished check is left out so that the refresh does not check the task again.
  await invalidateQueriesExceptSchemaLoad(
    queryClient,
    (query) => query.queryHash === taskFinishedQueryHash
  );
}

// invalidation-at-callsite: the end of a merge or rebase task, not a mutation, makes every query read from the branch stale.
/** Refreshes every query once when the task ends, also when the user has left the page that started it. */
export function useRefreshQueriesOnTaskEnd(taskId: string | null) {
  const queryClient = useQueryClient();

  React.useEffect(() => {
    if (taskId) refreshQueriesWhenTaskEnds(queryClient, taskId);
  }, [queryClient, taskId]);
}

type RefreshOnTaskEndNavigationState = { refreshOnTaskEndTaskId: string };

export function buildRefreshOnTaskEndNavigationState(
  taskId: string
): RefreshOnTaskEndNavigationState {
  return { refreshOnTaskEndTaskId: taskId };
}

export function getRefreshOnTaskEndTaskId(state: unknown): string | null {
  if (typeof state !== "object" || state === null || !("refreshOnTaskEndTaskId" in state)) {
    return null;
  }
  const { refreshOnTaskEndTaskId } = state;
  return typeof refreshOnTaskEndTaskId === "string" ? refreshOnTaskEndTaskId : null;
}

// Read once, then cleared from history, so a reload or back navigation does not check the task again.
export function useRefreshOnTaskEndTaskIdFromNavigation(): string | null {
  const location = useLocation();
  const navigate = useNavigate();
  const [taskId] = React.useState(() => getRefreshOnTaskEndTaskId(location.state));

  React.useEffect(() => {
    if (getRefreshOnTaskEndTaskId(location.state) === null) return;
    navigate(
      { pathname: location.pathname, search: location.search, hash: location.hash },
      { replace: true, state: null }
    );
  }, [location, navigate]);

  return taskId;
}
