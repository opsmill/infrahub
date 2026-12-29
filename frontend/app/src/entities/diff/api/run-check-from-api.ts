import { graphql, graphqlClient, type VariablesOf } from "@/shared/api/graphql/client";

const RUN_CHECK = graphql(`
  mutation RUN_CHECK(
    $proposedChangeId: String!
    $checkType: CheckType
    $retryFailedOnly: Boolean
    $validatorId: String
    $checkIds: [String!]
  ) {
    CoreProposedChangeRunCheck(
      data: {
        id: $proposedChangeId
        check_type: $checkType
        retry_failed_only: $retryFailedOnly
        validator_id: $validatorId
        check_ids: $checkIds
      }
    ) {
      ok
    }
  }
`);

export interface RunCheckFromApiParams extends VariablesOf<typeof RUN_CHECK> {}

export const runCheckFromApi = (variables: RunCheckFromApiParams) => {
  return graphqlClient.mutate({
    mutation: RUN_CHECK,
    variables,
    // The action reports all refused requests together with the ones that started.
    context: { processErrorMessage: () => {} },
  });
};
