import { jsonToGraphQLQuery, VariableType } from "json-to-graphql-query";

import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import { targetLineageFragment } from "@/shared/api/graphql/fragments";
import type { ContextParams } from "@/shared/api/types";

import type { TargetLineageResponse } from "@/entities/nodes/object/api/get-node-metadata-from-api";

type GetTargetLineageResponse = Record<
  string,
  { edges: Array<{ node_metadata: TargetLineageResponse | null }> } | undefined
>;

interface GetTargetLineageQueryParams {
  objectKind: string;
}

const getTargetLineageQuery = ({ objectKind }: GetTargetLineageQueryParams) => {
  const query = {
    query: {
      __name: `GetTargetLineage${objectKind}`,
      __variables: {
        ids: "[ID]",
      },
      [objectKind]: {
        __args: {
          ids: new VariableType("ids"),
        },
        edges: {
          node_metadata: targetLineageFragment,
        },
      },
    },
  };

  return graphql(jsonToGraphQLQuery(query));
};

export interface GetTargetLineageFromApiParams extends ContextParams, GetTargetLineageQueryParams {
  objectId: string;
}

export const getTargetLineageFromApi = async ({
  objectKind,
  objectId,
  branchName,
  atDate,
}: GetTargetLineageFromApiParams) => {
  return graphqlClient.query<GetTargetLineageResponse>({
    query: getTargetLineageQuery({ objectKind }),
    variables: { ids: [objectId] },
    context: {
      branch: branchName,
      date: atDate,
    },
  });
};
