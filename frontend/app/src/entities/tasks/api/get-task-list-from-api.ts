import { graphql, graphqlClient, type VariablesOf } from "@/shared/api/graphql/client";

export const GET_TASK_LIST = graphql(`
  query GET_TASK_LIST(
    $offset: Int
    $limit: Int
    $search: String
    $branchName: String
    $state: [StateType]
    $relatedNodeIds: [String]
    $workflowType: [WorkflowType]
    $workflow: [String]
    $expectedStartAfter: DateTime
    $expectedStartBefore: DateTime
  ) {
    InfrahubTask(
      offset: $offset
      limit: $limit
      q: $search
      branch: $branchName
      state: $state
      related_node__ids: $relatedNodeIds
      workflow_type: $workflowType
      workflow: $workflow
      expected_start_after: $expectedStartAfter
      expected_start_before: $expectedStartBefore
    ) {
      count
      edges {
        node {
          id
          branch
          related_nodes {
            id
            kind
          }
          title
          updated_at
          state
          progress
          workflow
          workflow_type
        }
      }
    }
  }
`);

export interface GetTaskListFromApiParams extends VariablesOf<typeof GET_TASK_LIST> {}

export interface TaskRequestOptions {
  silenceErrors?: boolean;
}

// A silenced caller renders its own error state, so the client's toast is skipped.
export function getTaskListFromApi(
  variables?: GetTaskListFromApiParams,
  { silenceErrors = false }: TaskRequestOptions = {}
) {
  return graphqlClient.query({
    query: GET_TASK_LIST,
    variables,
    context: silenceErrors ? { processErrorMessage: () => {} } : undefined,
  });
}
