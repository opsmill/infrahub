import { jsonToGraphQLQuery, VariableType } from "json-to-graphql-query";

import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import { nodeCoreFragment } from "@/shared/api/graphql/fragments";
import { addAttributesToRequest, addRelationshipsToRequest } from "@/shared/api/graphql/utils";
import type { ContextParams } from "@/shared/api/types";

import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

interface GetSearchResultObjectsQueryParams {
  objectKind: string;
  attributes: AttributeSchema[];
  relationships: RelationshipSchema[];
}

const getSearchResultObjectsQuery = ({
  objectKind,
  attributes,
  relationships,
}: GetSearchResultObjectsQueryParams) => {
  return graphql(
    jsonToGraphQLQuery({
      query: {
        __name: `GetSearchResultObjects${objectKind}`,
        __variables: {
          ids: "[ID]",
        },
        [objectKind]: {
          __args: {
            ids: new VariableType("ids"),
          },
          edges: {
            node: {
              ...nodeCoreFragment,
              ...addAttributesToRequest(attributes, { withMetadata: true }),
              ...addRelationshipsToRequest(relationships, { withMetadata: true }),
            },
          },
        },
      },
    })
  );
};

export interface GetSearchResultObjectsFromApiParams
  extends ContextParams,
    GetSearchResultObjectsQueryParams {
  objectIds: string[];
}

export async function getSearchResultObjectsFromApi({
  objectKind,
  objectIds,
  attributes,
  relationships,
  branchName,
  atDate,
}: GetSearchResultObjectsFromApiParams) {
  return graphqlClient.query({
    query: getSearchResultObjectsQuery({ objectKind, attributes, relationships }),
    variables: { ids: objectIds },
    context: {
      branch: branchName,
      date: atDate,
    },
  });
}
