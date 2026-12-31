import { hashKey, type QueryClient } from "@tanstack/react-query";

import { invalidateQueriesExceptSchemaLoad } from "@/entities/schema/ui/queries/invalidate-queries-except-schema-load";
import { isTaskFinishedQueryOptions } from "@/entities/tasks/ui/queries/is-task-finished.query";

/** Refreshes every query after a merge or a rebase, because it can change any data read from the branch. */
export function refreshQueriesAfterTask(queryClient: QueryClient, taskId: string) {
  const taskFinishedQueryHash = hashKey(isTaskFinishedQueryOptions({ taskId }).queryKey);
  // The finished check is left out so that the refresh does not check the task again.
  return invalidateQueriesExceptSchemaLoad(
    queryClient,
    (query) => query.queryHash === taskFinishedQueryHash
  );
}
