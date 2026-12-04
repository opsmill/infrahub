import { graphql, graphqlClient, type VariablesOf } from "@/shared/api/graphql/client";
import type { BranchContextParams } from "@/shared/api/types";

const SYNC_REPOSITORY = graphql(`
  mutation SYNC_REPOSITORY($repositoryId: String!) {
    InfrahubRepositorySync(data: { id: $repositoryId }) {
      ok
      task {
        id
      }
    }
  }
`);

export interface SyncRepositoryFromApiParams
  extends BranchContextParams,
    VariablesOf<typeof SYNC_REPOSITORY> {}

export const syncRepositoryFromApi = async ({
  repositoryId,
  branchName,
}: SyncRepositoryFromApiParams) => {
  return graphqlClient.mutate({
    mutation: SYNC_REPOSITORY,
    variables: {
      repositoryId,
    },
    context: { branch: branchName },
  });
};
