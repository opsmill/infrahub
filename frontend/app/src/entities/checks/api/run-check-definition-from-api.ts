import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

const runCheckDefinitionMutation = graphql(`
  mutation RunCheckDefinition($id: String!, $nodes: [String!]) {
    CoreCheckDefinitionRun(data: { id: $id, nodes: $nodes }, wait_until_completion: false) {
      ok
      task {
        id
      }
    }
  }
`);

export interface RunCheckDefinitionFromApiParams extends BranchContextParams {
  checkDefinitionId: string;
  targetNodeIds?: string[];
}

export const runCheckDefinitionFromApi = async ({
  branchName,
  checkDefinitionId,
  targetNodeIds,
}: RunCheckDefinitionFromApiParams) => {
  return graphqlClient.mutate({
    mutation: runCheckDefinitionMutation,
    variables: {
      id: checkDefinitionId,
      ...(targetNodeIds?.length ? { nodes: targetNodeIds } : {}),
    },
    context: {
      branch: branchName,
      // The run's own notification shows the backend's reason, so an error toast would repeat it.
      processErrorMessage: () => {},
    },
  });
};
