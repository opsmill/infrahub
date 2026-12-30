import { graphql, graphqlClient, type VariablesOf } from "@/shared/api/graphql/client";

const GET_VALIDATORS = graphql(`
  query GET_CORE_VALIDATORS($id: ID!) {
    CoreValidator(proposed_change__ids: [$id]) {
      edges {
        node {
          id
          display_label
          conclusion {
            value
          }
          started_at {
            value
          }
          completed_at {
            value
          }
          state {
            value
          }
          checks {
            count
          }
          failed_checks: checks(conclusion__values: ["failure", "unknown"]) {
            count
          }
          unknown_checks: checks(conclusion__values: ["unknown"]) {
            count
          }
          ... on CoreRepositoryValidator {
            git_conflicts: checks(kind__value: "MergeConflictCheck", conclusion__value: "failure") {
              count
            }
          }
          ... on CoreArtifactValidator {
            definition {
              node {
                id
                display_label
                artifact_name {
                  value
                }
                __typename
              }
            }
          }
          __typename
        }
      }
    }
  }
`);

interface getValidatorsFromApiParams extends VariablesOf<typeof GET_VALIDATORS> {}

export const getValidatorsFromApi = async (variables: getValidatorsFromApiParams) => {
  return graphqlClient.query({ query: GET_VALIDATORS, variables });
};
