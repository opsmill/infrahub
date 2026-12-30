import { jsonToGraphQLQuery, VariableType } from "json-to-graphql-query";

import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import { nodeMetadataFragment } from "@/shared/api/graphql/fragments";
import type { InfrahubMetadataNode, InfrahubOwnership } from "@/shared/api/graphql/generated/types";
import type { ContextParams } from "@/shared/api/types";

import type { UserTimestampMetadata } from "@/entities/nodes/object/domain/model/node-metadata";

export type MetadataNodeResponse = Omit<InfrahubMetadataNode, "__typename">;

export interface OwnershipResponse extends Pick<InfrahubOwnership, "origin"> {
  origin_node: MetadataNodeResponse | null;
  owners: MetadataNodeResponse[];
}

export interface LineageMetadataResponse {
  ownership: OwnershipResponse | null;
  sources: MetadataNodeResponse[];
}

export interface TargetLineageMetadataResponse {
  target_ownership?: OwnershipResponse | null;
  target_sources?: MetadataNodeResponse[];
  target_field_ownership?: Array<{ field: string; ownership: OwnershipResponse }> | null;
  target_field_sources?: Array<{ field: string; sources: MetadataNodeResponse[] }> | null;
}

export interface NodeMetadataResponse extends UserTimestampMetadata, LineageMetadataResponse {}

type GetNodeMetadataResponse = Record<
  string,
  { edges: Array<{ node_metadata: NodeMetadataResponse | null }> } | undefined
>;

interface GetNodeMetadataQueryParams {
  objectKind: string;
}

const getNodeMetadataQuery = ({ objectKind }: GetNodeMetadataQueryParams) => {
  const query = {
    query: {
      __name: `GetNodeMetadata${objectKind}`,
      __variables: {
        ids: "[ID]",
      },
      [objectKind]: {
        __args: {
          ids: new VariableType("ids"),
        },
        edges: nodeMetadataFragment,
      },
    },
  };

  return graphql(jsonToGraphQLQuery(query));
};

export interface GetNodeMetadataFromApiParams extends ContextParams, GetNodeMetadataQueryParams {
  objectId: string;
}

export const getNodeMetadataFromApi = async ({
  objectId,
  objectKind,
  branchName,
  atDate,
}: GetNodeMetadataFromApiParams) => {
  return graphqlClient.query<GetNodeMetadataResponse>({
    query: getNodeMetadataQuery({ objectKind }),
    variables: { ids: [objectId] },
    context: {
      branch: branchName,
      date: atDate,
    },
  });
};
