import { jsonToGraphQLQuery, VariableType } from "json-to-graphql-query";

import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import { nodeCoreFragment } from "@/shared/api/graphql/fragments";
import type { BranchRelativePermissionDecision } from "@/shared/api/graphql/generated/types";
import { addAttributesToRequest, addRelationshipsToRequest } from "@/shared/api/graphql/utils";
import type { ContextParams } from "@/shared/api/types";

import type { LineageMetadataResponse } from "@/entities/nodes/object/api/get-node-metadata-from-api";
import type {
  NodeAttribute,
  NodeAttributeMetadata,
  NodeCore,
  NodeCorePropertyValue,
  NodeRelationshipEdgeWithMetadata,
  NodeRelationshipMany,
} from "@/entities/nodes/object/domain/model/node";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

export interface NodeAttributeWithMetadataResponse
  extends NodeAttribute,
    NodeAttributeMetadata,
    LineageMetadataResponse {}

export interface NodeRelationshipOneWithMetadataResponse
  extends NodeRelationshipEdgeWithMetadata,
    LineageMetadataResponse {}

export interface NodeRelationshipManyWithMetadataResponse
  extends NodeRelationshipMany,
    LineageMetadataResponse {
  edges: Array<NodeRelationshipEdgeWithMetadata>;
}

export interface FieldPermissionResponse {
  field: string;
  update: BranchRelativePermissionDecision;
}

export interface NodeMetadataPermissionsResponse {
  permissions: { fields: Array<FieldPermissionResponse> } | null;
}

export type NodeObjectWithMetadataResponse = NodeCore &
  Record<
    string,
    | NodeAttributeWithMetadataResponse
    | NodeRelationshipOneWithMetadataResponse
    | NodeRelationshipManyWithMetadataResponse
    | NodeCorePropertyValue
  >;

type GetObjectResponse = Record<
  string,
  | {
      edges: Array<{
        node: NodeObjectWithMetadataResponse;
        node_metadata: NodeMetadataPermissionsResponse | null;
      }>;
    }
  | undefined
>;

interface GetObjectQueryParams {
  schemaKind: string;
  objectId: string;
  attributes: AttributeSchema[];
  relationships: RelationshipSchema[];
  relationshipFragment?: Record<string, string>;
}

const getObjectQuery = ({
  schemaKind,
  attributes,
  relationships,
  relationshipFragment,
}: Omit<GetObjectQueryParams, "objectId">) => {
  return graphql(
    jsonToGraphQLQuery({
      query: {
        __name: `GetObject${schemaKind}`,
        __variables: {
          ids: "[ID]",
        },
        [schemaKind]: {
          __args: {
            ids: new VariableType("ids"),
          },
          edges: {
            node: {
              ...nodeCoreFragment,
              ...addAttributesToRequest(attributes, { withMetadata: true }),
              ...addRelationshipsToRequest(relationships, {
                relationshipFragment,
                withMetadata: true,
              }),
            },
            node_metadata: {
              permissions: { fields: { field: true, update: true } },
            },
          },
        },
      },
    })
  );
};

export interface GetObjectFromApiParams extends ContextParams, GetObjectQueryParams {}

export async function getObjectFromApi({
  schemaKind,
  objectId,
  attributes,
  relationships,
  relationshipFragment,
  branchName,
  atDate,
}: GetObjectFromApiParams) {
  return graphqlClient.query<GetObjectResponse>({
    query: getObjectQuery({
      schemaKind,
      attributes,
      relationships,
      relationshipFragment,
    }),
    variables: { ids: [objectId] },
    context: {
      branch: branchName,
      date: atDate,
    },
  });
}
