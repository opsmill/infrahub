import { jsonToGraphQLQuery, VariableType } from "json-to-graphql-query";

import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import { targetLineageMetadataFragment } from "@/shared/api/graphql/fragments";
import type { ContextParams } from "@/shared/api/types";

import type { TargetLineageMetadataResponse } from "@/entities/nodes/object/api/get-node-metadata-from-api";

type GetTargetLineageMetadataResponse = Record<
  string,
  { edges: Array<{ node_metadata: TargetLineageMetadataResponse | null }> } | undefined
>;

interface GetTargetLineageMetadataQueryParams {
  objectKind: string;
}

const getTargetLineageMetadataQuery = ({ objectKind }: GetTargetLineageMetadataQueryParams) => {
  const query = {
    query: {
      __name: `GetTargetLineageMetadata${objectKind}`,
      __variables: {
        ids: "[ID]",
      },
      [objectKind]: {
        __args: {
          ids: new VariableType("ids"),
        },
        edges: {
          node_metadata: targetLineageMetadataFragment,
        },
      },
    },
  };

  return graphql(jsonToGraphQLQuery(query));
};

export interface GetTargetLineageMetadataFromApiParams
  extends ContextParams,
    GetTargetLineageMetadataQueryParams {
  objectId: string;
}

export const getTargetLineageMetadataFromApi = async ({
  objectKind,
  objectId,
  branchName,
  atDate,
}: GetTargetLineageMetadataFromApiParams) => {
  return graphqlClient.query<GetTargetLineageMetadataResponse>({
    query: getTargetLineageMetadataQuery({ objectKind }),
    variables: { ids: [objectId] },
    context: {
      branch: branchName,
      date: atDate,
    },
  });
};
