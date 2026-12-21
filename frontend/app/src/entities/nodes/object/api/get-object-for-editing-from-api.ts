import { jsonToGraphQLQuery, VariableType } from "json-to-graphql-query";

import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import {
  lineageMetadataFragment,
  nodeCoreFragment,
  targetLineageMetadataFragment,
} from "@/shared/api/graphql/fragments";
import { addAttributesToRequest, addRelationshipsToRequest } from "@/shared/api/graphql/utils";
import type { ContextParams } from "@/shared/api/types";
import { getRelationshipsForForm } from "@/shared/components/form/utils/getRelationshipsForForm";

import type { NodeSchema, ProfileSchema } from "@/entities/schema/domain/model/schema";
import { isProfileOrTemplateSchema } from "@/entities/schema/domain/rules/is-profile-or-template-schema";
import { isTemplateSchema } from "@/entities/schema/domain/rules/is-template-schema";
import { getSchema } from "@/entities/schema/domain/use-cases/get-schema";

export interface GetObjectForEditingFromApiParams extends ContextParams {
  schema: NodeSchema | ProfileSchema;
  objectId: string;
  extraRelationshipNames?: string[];
}

export async function getObjectForEditingFromApi({
  schema,
  objectId,
  extraRelationshipNames = [],
  branchName,
  atDate,
}: GetObjectForEditingFromApiParams) {
  let objectSchema = schema;
  if (isTemplateSchema(schema)) {
    const { schema: nodeSchemaOfTemplate } = getSchema(schema.name);
    if (nodeSchemaOfTemplate) {
      objectSchema = nodeSchemaOfTemplate;
    }
  }

  const formRelationships = getRelationshipsForForm(schema, true);
  const extraRelationships = (schema.relationships ?? []).filter(
    (r) =>
      extraRelationshipNames.includes(r.name) && !formRelationships.some((fr) => fr.name === r.name)
  );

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
            ...addRelationshipsToRequest([...formRelationships, ...extraRelationships], {
              withMetadata: true,
            }),
            // `generate_profile` can be true while the GraphQL type exposes no `profiles` field.
            ...((objectSchema.relationships ?? []).some((rel) => rel.name === "profiles")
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
            permissions: { fields: { field: true, update: true } },
            ...lineageMetadataFragment,
            ...(isProfileOrTemplateSchema(schema) && targetLineageMetadataFragment),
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
