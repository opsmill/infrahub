import { type QueryClient, QueryObserver } from "@tanstack/react-query";

import { isTaskFinishedQueryOptions } from "@/entities/tasks/ui/queries/is-task-finished.query";

/** Resolves once the task ended or is no longer checked, also after the component that started it is gone. */
export function waitForTaskEnd(queryClient: QueryClient, taskId: string): Promise<void> {
  const observer = new QueryObserver(queryClient, isTaskFinishedQueryOptions({ taskId }));

  return new Promise((resolve) => {
    const unsubscribe = observer.subscribe(({ data, isStale }) => {
      if (data === undefined || isStale) return;
      unsubscribe();
      resolve();
    });
  });
}
