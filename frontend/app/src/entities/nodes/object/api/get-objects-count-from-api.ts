import { jsonToGraphQLQuery, VariableType } from "json-to-graphql-query";

import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import { addFiltersToRequest } from "@/shared/api/graphql/utils";
import type { ContextParams } from "@/shared/api/types";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";

export interface getObjectsCountQueryParams {
  objectKind: string;
  filters?: Array<Filter>;
  hasIds?: boolean;
}

const getObjectsCountQuery = ({ objectKind, filters, hasIds }: getObjectsCountQueryParams) => {
  const query = {
    query: {
      __name: `GetObjectsCount${objectKind}`,
      ...(hasIds && { __variables: { ids: "[ID]" } }),
      [objectKind]: {
        __args: {
          ...(hasIds && { ids: new VariableType("ids") }),
          ...(filters ? addFiltersToRequest(filters) : {}),
        },
        count: true,
      },
    },
  };

  return graphql(jsonToGraphQLQuery(query));
};

export interface GetObjectsCountFromApiParams extends ContextParams {
  objectKind: string;
  filters?: Array<Filter>;
  ids?: string[];
}

export const getObjectsCountFromApi = async ({
  objectKind,
  filters,
  ids,
  branchName,
  atDate,
}: GetObjectsCountFromApiParams) => {
  return graphqlClient.query({
    query: getObjectsCountQuery({ objectKind, filters, hasIds: ids !== undefined }),
    ...(ids && { variables: { ids } }),
    context: {
      branch: branchName,
      date: atDate,
      processErrorMessage: () => {},
    },
  });
};
