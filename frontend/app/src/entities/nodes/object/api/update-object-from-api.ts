import { jsonToGraphQLQuery, VariableType } from "json-to-graphql-query";

import { graphql, graphqlClient } from "@/shared/api/graphql/client";
import { getRelationshipManyPayload } from "@/shared/api/graphql/relationship-payload";
import type { GraphQLRequestContext } from "@/shared/api/graphql/types";
import type { BranchContextParams } from "@/shared/api/types";
import {
  RELATIONSHIP_BULK_ADD_PREFIX,
  RELATIONSHIP_BULK_REMOVE_PREFIX,
} from "@/shared/components/form/constants";

import { getRelationshipMutation } from "@/entities/nodes/object/domain/rules/get-relationship-mutations";

export interface UpdateObjectFromApiParams extends BranchContextParams {
  objectKind: string;
  data: Record<string, unknown>;
  profileIds?: Array<string>;
  file?: File;
  processErrorMessage?: GraphQLRequestContext["processErrorMessage"];
}

interface RelationshipPeersOfParams {
  data: Record<string, unknown>;
  prefix: string;
}

function relationshipPeersOf({ data, prefix }: RelationshipPeersOfParams) {
  return Object.fromEntries(
    Object.entries(data).flatMap(([key, value]) =>
      key.startsWith(prefix) ? [[key.slice(prefix.length), value]] : []
    )
  );
}

export function updateObjectFromApi({
  data,
  objectKind,
  profileIds,
  branchName,
  file,
  processErrorMessage,
}: UpdateObjectFromApiParams) {
  const objectData = Object.fromEntries(
    Object.entries(data).filter(
      ([key]) =>
        !key.startsWith(RELATIONSHIP_BULK_ADD_PREFIX) &&
        !key.startsWith(RELATIONSHIP_BULK_REMOVE_PREFIX)
    )
  );
  const relationshipAddData = relationshipPeersOf({ data, prefix: RELATIONSHIP_BULK_ADD_PREFIX });
  const relationshipRemoveData = relationshipPeersOf({
    data,
    prefix: RELATIONSHIP_BULK_REMOVE_PREFIX,
  });

  const objectMutation = {
    ...(file && { __variables: { file: "Upload!" } }),
    [`${objectKind}Update`]: {
      __args: {
        data: {
          ...objectData,
          ...(profileIds !== undefined
            ? {
                profiles: getRelationshipManyPayload(
                  profileIds.map((profileId) => ({ id: profileId }))
                ),
              }
            : {}),
        },
        ...(file && { file: new VariableType("file") }),
      },
      object: {
        id: true,
        display_label: true,
        hfid: true,
        __typename: true,
      },
    },
  };

  const relationshipAddMutation =
    objectData?.id && Object.entries(relationshipAddData)?.length
      ? getRelationshipMutation({
          id: objectData.id as string,
          data: relationshipAddData as Record<string, Array<{ id: string }>>,
          mutation: "RelationshipAdd",
        })
      : {};

  const relationshipRemoveMutation =
    objectData?.id && Object.entries(relationshipRemoveData)?.length
      ? getRelationshipMutation({
          id: objectData.id as string,
          data: relationshipRemoveData as Record<string, Array<{ id: string }>>,
          mutation: "RelationshipRemove",
        })
      : {};

  const mutation = jsonToGraphQLQuery({
    mutation: {
      ...objectMutation,
      ...relationshipAddMutation,
      ...relationshipRemoveMutation,
    },
  });

  return graphqlClient.mutate({
    mutation: graphql(mutation),
    variables: file ? { file } : undefined,
    context: {
      branch: branchName,
      ...(processErrorMessage && { processErrorMessage }),
    },
  });
}
