import { graphql, graphqlClient, type VariablesOf } from "@/shared/api/graphql/client";

const GET_VALIDATOR_DETAILS = graphql(`
  query GET_VALIDATOR_DETAILS(
    $ids: [ID!]
    $checksOffset: Int
    $checksLimit: Int
    $checkIds: [ID!]
  ) {
    CoreValidator(ids: $ids) {
      edges {
        node {
          id
          checks(ids: $checkIds, offset: $checksOffset, limit: $checksLimit, failed_first: true) {
            count
            edges {
              node {
                id
                display_label
                name {
                  value
                }
                message {
                  value
                }
                severity {
                  value
                }
                conclusion {
                  value
                }
                kind {
                  value
                }
                origin {
                  value
                }
                created_at {
                  value
                }
                ... on CoreDataCheck {
                  conflicts {
                    value
                  }
                }
                ... on CoreSchemaCheck {
                  conflicts {
                    value
                  }
                }
                __typename
              }
            }
          }
        }
      }
    }
  }
`);

export interface GetValidatorDetailsFromApiParams
  extends VariablesOf<typeof GET_VALIDATOR_DETAILS> {}

export function getValidatorDetailsFromApi(variables: GetValidatorDetailsFromApiParams) {
  return graphqlClient.query({
    query: GET_VALIDATOR_DETAILS,
    variables,
  });
}
