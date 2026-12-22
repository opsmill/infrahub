import { jsonToGraphQLQuery, VariableType } from "json-to-graphql-query";

import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import { lineageMetadataFragment } from "@/shared/api/graphql/fragments";
import type { ContextParams } from "@/shared/api/types";

import type { LineageMetadataResponse } from "@/entities/nodes/object/api/get-node-metadata-from-api";

type GetRelationshipLineageMetadataResponse = Record<
  string,
  { edges: Array<{ node: Record<string, LineageMetadataResponse> | null }> } | undefined
>;

interface GetRelationshipLineageMetadataQueryParams {
  objectKind: string;
  relationshipName: string;
}

const getRelationshipLineageMetadataQuery = ({
  objectKind,
  relationshipName,
}: GetRelationshipLineageMetadataQueryParams) => {
  const query = {
    query: {
      __name: `GetRelationshipLineageMetadata${objectKind}_${relationshipName}`,
      __variables: {
        ids: "[ID]",
      },
      [objectKind]: {
        __args: {
          ids: new VariableType("ids"),
        },
        edges: {
          node: {
            [relationshipName]: lineageMetadataFragment,
          },
        },
      },
    },
  };

  return graphql(jsonToGraphQLQuery(query));
};

export interface GetRelationshipLineageMetadataFromApiParams
  extends ContextParams,
    GetRelationshipLineageMetadataQueryParams {
  objectId: string;
}

export const getRelationshipLineageMetadataFromApi = async ({
  objectKind,
  objectId,
  relationshipName,
  branchName,
  atDate,
}: GetRelationshipLineageMetadataFromApiParams) => {
  return graphqlClient.query<GetRelationshipLineageMetadataResponse>({
    query: getRelationshipLineageMetadataQuery({ objectKind, relationshipName }),
    variables: { ids: [objectId] },
    context: {
      branch: branchName,
      date: atDate,
    },
  });
};
