import { jsonToGraphQLQuery, VariableType } from "json-to-graphql-query";

import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import { nodeCoreFragment } from "@/shared/api/graphql/fragments";
import type { GraphQLResult } from "@/shared/api/graphql/types";
import { addFiltersToRequest, addOrderByToRequest } from "@/shared/api/graphql/utils";
import type { ContextParams } from "@/shared/api/types";

import type { ExportColumn } from "@/entities/nodes/object/domain/model/object-export";

type ExportFilters = Parameters<typeof addFiltersToRequest>[0];
type ExportSort = Parameters<typeof addOrderByToRequest>[0];

const peerSelection = {
  node: {
    id: true,
    hfid: true,
    display_label: true,
  },
};

const nodeMetadataSelection = {
  node_metadata: {
    created_at: true,
    updated_at: true,
    created_by: { display_label: true },
    updated_by: { display_label: true },
  },
};

const getColumnSelection = (column: ExportColumn): Array<[string, object]> => {
  switch (column.source) {
    case "attribute":
      return [[column.name, { value: true }]];
    case "relationship":
      return [
        [column.name, column.cardinality === "many" ? { edges: peerSelection } : peerSelection],
      ];
    default:
      return [];
  }
};

interface GetObjectsForExportQueryParams {
  kind: string;
  columns: ExportColumn[];
  filters: ExportFilters;
  sort: ExportSort | null;
  hasIds: boolean;
  includeMetadata: boolean;
}

const getObjectsForExportQuery = ({
  kind,
  columns,
  filters,
  sort,
  hasIds,
  includeMetadata,
}: GetObjectsForExportQueryParams) => {
  return graphql(
    jsonToGraphQLQuery({
      query: {
        __name: `ExportObjects${kind}`,
        __variables: {
          limit: "Int!",
          offset: "Int!",
          ...(hasIds && { ids: "[ID]" }),
        },
        [kind]: {
          __args: {
            limit: new VariableType("limit"),
            offset: new VariableType("offset"),
            ...(hasIds && { ids: new VariableType("ids") }),
            ...(filters.length ? addFiltersToRequest(filters) : {}),
            ...(sort?.length ? addOrderByToRequest(sort) : {}),
          },
          edges: {
            node: {
              ...nodeCoreFragment,
              ...Object.fromEntries(columns.flatMap(getColumnSelection)),
            },
            ...(includeMetadata && nodeMetadataSelection),
          },
        },
      },
    })
  );
};

export interface GetObjectsForExportFromApiParams extends ContextParams {
  kind: string;
  columns: ExportColumn[];
  filters: ExportFilters;
  sort: ExportSort | null;
  ids?: string[];
  includeMetadata: boolean;
  limit: number;
  offset: number;
}

export async function getObjectsForExportFromApi({
  kind,
  columns,
  filters,
  sort,
  ids,
  includeMetadata,
  limit,
  offset,
  branchName,
  atDate,
}: GetObjectsForExportFromApiParams): Promise<GraphQLResult<unknown>> {
  return graphqlClient.query({
    query: getObjectsForExportQuery({
      kind,
      columns,
      filters,
      sort,
      hasIds: ids !== undefined,
      includeMetadata,
    }),
    variables: { limit, offset, ...(ids && { ids }) },
    context: {
      branch: branchName,
      date: atDate,
      // The caller reports the failure, so the client's error toast would repeat it.
      processErrorMessage: () => {},
    },
  });
}
