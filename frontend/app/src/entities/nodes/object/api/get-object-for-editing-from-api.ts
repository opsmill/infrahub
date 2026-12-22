import { jsonToGraphQLQuery, VariableType } from "json-to-graphql-query";

import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import {
  lineageMetadataFragment,
  nodeCoreFragment,
  targetLineageMetadataFragment,
} from "@/shared/api/graphql/fragments";
import { addAttributesToRequest, addRelationshipsToRequest } from "@/shared/api/graphql/utils";
import type { ContextParams } from "@/shared/api/types";

import type {
  NodeSchema,
  ProfileSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";

export interface GetObjectForEditingFromApiParams extends ContextParams {
  schema: NodeSchema | ProfileSchema;
  objectId: string;
  relationships: RelationshipSchema[];
  includeProfiles: boolean;
  includeTargetMetadata: boolean;
}

export async function getObjectForEditingFromApi({
  schema,
  objectId,
  relationships,
  includeProfiles,
  includeTargetMetadata,
  branchName,
  atDate,
}: GetObjectForEditingFromApiParams) {
  const queryString = jsonToGraphQLQuery({
    query: {
      __name: "GetObjectForEditForm",
      __variables: {
        ids: "[ID]",
      },
      [schema.kind as string]: {
        __args: {
          ids: new VariableType("ids"),
        },
        edges: {
          node: {
            ...nodeCoreFragment,
            ...addAttributesToRequest(schema.attributes ?? [], { withMetadata: true }),
            ...addRelationshipsToRequest(relationships, {
              withMetadata: true,
            }),
            // `generate_profile` can be true while the GraphQL type exposes no `profiles` field.
            ...(includeProfiles
              ? {
                  profiles: {
                    edges: {
                      node: {
                        ...nodeCoreFragment,
                        profile_priority: {
                          value: true,
                        },
                      },
                    },
                  },
                }
              : undefined),
          },
          node_metadata: {
            permissions: {
              hand_over: true,
              fields: { field: true, update: true },
              update: true,
              delete: true,
            },
            ...lineageMetadataFragment,
            ...(includeTargetMetadata && targetLineageMetadataFragment),
          },
        },
      },
    },
  });

  return graphqlClient.query({
    query: graphql(queryString),
    variables: { ids: [objectId] },
    context: {
      branch: branchName,
      date: atDate,
    },
  });
}
