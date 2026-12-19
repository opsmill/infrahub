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

export function updateObjectFromApi({
  data,
  objectKind,
  profileIds,
  branchName,
  file,
  processErrorMessage,
}: UpdateObjectFromApiParams) {
  const objectData: Record<string, unknown> = Object.entries(data).reduce((acc, [key, value]) => {
    if (key.startsWith(RELATIONSHIP_BULK_REMOVE_PREFIX) && value === null) {
      // When using the reset to null value, we need to use the regular mutation and not the RelationshipRemove
      return {
        ...acc,
        [key.replace(RELATIONSHIP_BULK_REMOVE_PREFIX, "")]: getRelationshipManyPayload([]),
      };
    }

    if (
      key.startsWith(RELATIONSHIP_BULK_ADD_PREFIX) ||
      key.startsWith(RELATIONSHIP_BULK_REMOVE_PREFIX)
    ) {
      return acc;
    }

    return {
      ...acc,
      [key]: value,
    };
  }, {});

  const relationshipAddData = Object.entries(data).reduce((acc, [key, value]) => {
    if (key.startsWith(RELATIONSHIP_BULK_ADD_PREFIX)) {
      return {
        ...acc,
        [key.replace(RELATIONSHIP_BULK_ADD_PREFIX, "")]: value,
      };
    }

    return acc;
  }, {});

  const relationshipRemoveData = Object.entries(data).reduce((acc, [key, value]) => {
    if (!key.startsWith(RELATIONSHIP_BULK_REMOVE_PREFIX)) {
      return acc;
    }

    if (value === null) {
      // When using the reset to null value, we need to use the regular mutation and not the RelationshipRemove
      return acc;
    }

    return {
      ...acc,
      [key.replace(RELATIONSHIP_BULK_REMOVE_PREFIX, "")]: value,
    };
  }, {});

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
