import {
  type QueryClient,
  QueryObserver,
  type QueryState,
  queryOptions,
  skipToken,
} from "@tanstack/react-query";

import { isTaskFinished } from "@/entities/tasks/domain/use-cases/is-task-finished";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

const TASK_FINISHED_REFETCH_INTERVAL_MS = 5000;
// A task the server never lists, such as a purged one, would otherwise be checked for as long as the page stays open.
const TASK_FINISHED_MAX_CHECKS = 360;

export function isDoneChecking(state: QueryState<boolean>): boolean {
  return (
    state.data === true ||
    state.dataUpdateCount + state.errorUpdateCount >= TASK_FINISHED_MAX_CHECKS
  );
}

export function isTaskFinishedQueryOptions({ taskId }: { taskId: string | null }) {
  return queryOptions({
    queryKey: tasksQueryKeys.finished({ taskId: taskId ?? "" }),
    queryFn: taskId ? () => isTaskFinished({ taskId }) : skipToken,
    // A failed check keeps polling too, because the task can still end after it.
    refetchInterval: ({ state }) =>
      isDoneChecking(state) ? false : TASK_FINISHED_REFETCH_INTERVAL_MS,
    // Once done, a window focus, reconnect or remount must not check the task again.
    staleTime: ({ state }) => (isDoneChecking(state) ? Number.POSITIVE_INFINITY : 0),
  });
}

/** Keep watching a submitted task across navigation until it finishes or polling ends. */
export function waitForTaskEnd(client: QueryClient, taskId: string): Promise<boolean> {
  const observer = new QueryObserver(client, isTaskFinishedQueryOptions({ taskId }));
  if (isDoneChecking(observer.getCurrentQuery().state)) return Promise.resolve(true);
  return new Promise((resolve) => {
    const unsubscribe = client.getQueryCache().subscribe((event) => {
      if (event.type === "removed" && event.query === observer.getCurrentQuery()) stop(false);
    });
    function stop(refresh: boolean) {
      unsubscribe();
      observer.destroy();
      resolve(refresh);
    }
    observer.subscribe(() => {
      if (isDoneChecking(observer.getCurrentQuery().state)) stop(true);
    });
  });
}
