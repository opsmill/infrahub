import { hashKey, useQuery, useQueryClient } from "@tanstack/react-query";
import React from "react";
import { useLocation, useNavigate } from "react-router";

import { invalidateQueriesExceptSchemaLoad } from "@/entities/schema/ui/queries/invalidate-queries-except-schema-load";
import { isTaskFinishedQueryOptions } from "@/entities/tasks/ui/queries/is-task-finished.query";

// invalidation-at-callsite: the end of a merge or rebase task, not a mutation, makes every query read from the branch stale.
export function useRefreshQueriesOnTaskEnd(taskId: string | null) {
  const queryClient = useQueryClient();
  const taskFinishedQueryOptions = isTaskFinishedQueryOptions({ taskId });
  const taskFinishedQueryHash = hashKey(taskFinishedQueryOptions.queryKey);
  const { data: isFinished } = useQuery(taskFinishedQueryOptions);

  React.useEffect(() => {
    if (!isFinished) return;
    // The finished check is left out so that the refresh does not check the task again.
    invalidateQueriesExceptSchemaLoad(
      queryClient,
      (query) => query.queryHash === taskFinishedQueryHash
    );
  }, [isFinished, queryClient, taskFinishedQueryHash]);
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
