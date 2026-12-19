import { jsonToGraphQLQuery, VariableType } from "json-to-graphql-query";

import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import { dataLineageFragment } from "@/shared/api/graphql/fragments";
import type { ContextParams } from "@/shared/api/types";

import type { DataLineageResponse } from "@/entities/nodes/object/api/get-node-metadata-from-api";

type GetRelationshipLineageResponse = Record<
  string,
  { edges: Array<{ node: Record<string, DataLineageResponse> }> } | undefined
>;

interface GetRelationshipLineageQueryParams {
  objectKind: string;
  relationshipName: string;
}

const getRelationshipLineageQuery = ({
  objectKind,
  relationshipName,
}: GetRelationshipLineageQueryParams) => {
  const query = {
    query: {
      __name: `GetRelationshipLineage${objectKind}_${relationshipName}`,
      __variables: {
        ids: "[ID]",
      },
      [objectKind]: {
        __args: {
          ids: new VariableType("ids"),
        },
        edges: {
          node: {
            [relationshipName]: dataLineageFragment,
          },
        },
      },
    },
  };

  return graphql(jsonToGraphQLQuery(query));
};

export interface GetRelationshipLineageFromApiParams
  extends ContextParams,
    GetRelationshipLineageQueryParams {
  objectId: string;
}

export const getRelationshipLineageFromApi = async ({
  objectKind,
  objectId,
  relationshipName,
  branchName,
  atDate,
}: GetRelationshipLineageFromApiParams) => {
  return graphqlClient.query<GetRelationshipLineageResponse>({
    query: getRelationshipLineageQuery({ objectKind, relationshipName }),
    variables: { ids: [objectId] },
    context: {
      branch: branchName,
      date: atDate,
    },
  });
};
