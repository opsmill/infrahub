import { graphql, graphqlClient, type VariablesOf } from "@/shared/api/graphql/client";

const GET_BRANCHES_COUNT = graphql(`
  query GetBranchesCount($nameValue: String, $partialMatch: Boolean, $statusValue: BranchStatus, $createdById: ID, $branchedFromAfter: DateTime, $branchedFromBefore: DateTime, $createdAtAfter: DateTime, $createdAtBefore: DateTime, $updatedAtAfter: DateTime, $updatedAtBefore: DateTime, $deletingIds: [ID], $hasDeletingIds: Boolean!) {
    InfrahubBranch(name__value: $nameValue, partial_match: $partialMatch, status__value: $statusValue, node_metadata__created_by__id: $createdById, branched_from__after: $branchedFromAfter, branched_from__before: $branchedFromBefore, node_metadata__created_at__after: $createdAtAfter, node_metadata__created_at__before: $createdAtBefore, node_metadata__updated_at__after: $updatedAtAfter, node_metadata__updated_at__before: $updatedAtBefore) {
      count
    }
    deleting: InfrahubBranch(ids: $deletingIds, name__value: $nameValue, partial_match: $partialMatch, status__value: $statusValue, node_metadata__created_by__id: $createdById, branched_from__after: $branchedFromAfter, branched_from__before: $branchedFromBefore, node_metadata__created_at__after: $createdAtAfter, node_metadata__created_at__before: $createdAtBefore, node_metadata__updated_at__after: $updatedAtAfter, node_metadata__updated_at__before: $updatedAtBefore) @include(if: $hasDeletingIds) {
      count
    }
  }
`);

export type GetBranchesCountFromApiParams = Omit<
  VariablesOf<typeof GET_BRANCHES_COUNT>,
  "deletingIds" | "hasDeletingIds"
> & { deletingIds: string[] };

export const getBranchesCountFromApi = async ({
  nameValue,
  partialMatch,
  statusValue,
  createdById,
  branchedFromAfter,
  branchedFromBefore,
  createdAtAfter,
  createdAtBefore,
  updatedAtAfter,
  updatedAtBefore,
  deletingIds,
}: GetBranchesCountFromApiParams) => {
  return graphqlClient.query({
    query: GET_BRANCHES_COUNT,
    variables: {
      nameValue,
      partialMatch,
      statusValue,
      createdById,
      branchedFromAfter,
      branchedFromBefore,
      createdAtAfter,
      createdAtBefore,
      updatedAtAfter,
      updatedAtBefore,
      deletingIds,
      // The server reads an empty list as no filter, and would count every branch.
      hasDeletingIds: deletingIds.length > 0,
    },
  });
};
