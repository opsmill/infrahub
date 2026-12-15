import { graphql, graphqlClient } from "@/shared/api/graphql/client";

import type { TaskRequestOptions } from "@/entities/tasks/api/get-task-list-from-api";

export const GET_SCHEDULED_WORKFLOWS = graphql(`
  query GET_SCHEDULED_WORKFLOWS {
    InfrahubTaskScheduledWorkflows {
      edges {
        name
        schedules
        paused
        failed_count
        cancelled_count
        window_start
        window_end
        latest_run {
          id
          state
          expected_start_time
          start_time
        }
      }
    }
  }
`);

export function getScheduledWorkflowsFromApi({ silenceErrors = false }: TaskRequestOptions = {}) {
  return graphqlClient.query({
    query: GET_SCHEDULED_WORKFLOWS,
    context: silenceErrors ? { processErrorMessage: () => {} } : undefined,
  });
}
