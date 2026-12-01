import { graphql, graphqlClient } from "@/shared/api/graphql/client";

export const GET_SCHEDULED_WORKFLOWS = graphql(`
  query GET_SCHEDULED_WORKFLOWS {
    InfrahubTaskScheduledWorkflows {
      count
      edges {
        name
        workflow_type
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

export function getScheduledWorkflowsFromApi() {
  return graphqlClient.query({ query: GET_SCHEDULED_WORKFLOWS });
}
