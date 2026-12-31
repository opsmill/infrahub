import { type QueryClient, QueryObserver } from "@tanstack/react-query";

import { hasTaskFailed } from "@/entities/tasks/domain/use-cases/has-task-failed";
import {
  isDoneChecking,
  isTaskFinishedQueryOptions,
} from "@/entities/tasks/ui/queries/is-task-finished.query";

/** `unknown` when the checks ran out before the task ended, `interrupted` when the session ended first. */
export type TaskWaitResult = "ended" | "unknown" | "interrupted";

/** Waits for the end of a task, also after the component that started it is gone. */
export function waitForTaskEnd(queryClient: QueryClient, taskId: string): Promise<TaskWaitResult> {
  const observer = new QueryObserver(queryClient, isTaskFinishedQueryOptions({ taskId }));
  const { queryHash, state } = observer.getCurrentQuery();
  if (isDoneChecking(state)) return Promise.resolve(state.data === true ? "ended" : "unknown");

  return new Promise((resolve) => {
    const stopWaiting = (result: TaskWaitResult) => {
      unsubscribeFromTask();
      unsubscribeFromCache();
      resolve(result);
    };

    const unsubscribeFromTask = observer.subscribe(() => {
      const { state } = observer.getCurrentQuery();
      if (isDoneChecking(state)) stopWaiting(state.data === true ? "ended" : "unknown");
    });

    // An observer checks a query removed from the cache again from zero, for whoever signs in next.
    const unsubscribeFromCache = queryClient.getQueryCache().subscribe(({ type, query }) => {
      if (type === "removed" && query.queryHash === queryHash) stopWaiting("interrupted");
    });
  });
}

export async function waitForTaskResult(queryClient: QueryClient, taskId: string) {
  const waitResult = await waitForTaskEnd(queryClient, taskId);
  if (waitResult !== "ended") return waitResult;

  const hasFailed = await hasTaskFailed({ taskId }).catch(() => null);
  // The end of the session clears the cache, and the next user must not view this result.
  const { queryKey } = isTaskFinishedQueryOptions({ taskId });
  if (!queryClient.getQueryState(queryKey)) return "interrupted";

  if (hasFailed === null) return "unknown";
  return hasFailed ? "failed" : "completed";
}
