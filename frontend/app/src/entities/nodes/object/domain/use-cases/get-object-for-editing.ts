import type { ContextParams } from "@/shared/api/types";

import { getObjectForEditingFromApi } from "@/entities/nodes/object/api/get-object-for-editing-from-api";
import type {
  NodeMetadataPermissionsResponse,
  NodeObjectWithMetadataResponse,
} from "@/entities/nodes/object/api/get-object-from-api";
import { mapToNodeObjectWithMetadata } from "@/entities/nodes/object/api/node.mappers";
import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import type { ProfileData } from "@/entities/nodes/profiles/domain/model/profile";
import type { NodeSchema, ProfileSchema } from "@/entities/schema/domain/model/schema";

export interface GetObjectForEditingParams extends ContextParams {
  schema: NodeSchema | ProfileSchema;
  objectKind: string;
  objectId: string;
  extraRelationshipNames?: string[];
}

type ObjectForEditingNodeResponse = NodeObjectWithMetadataResponse & {
  profiles?: { edges: Array<{ node: ProfileData } | null> };
};

interface ObjectForEditingResponse {
  [kind: string]: {
    edges: Array<{
      node: ObjectForEditingNodeResponse;
      node_metadata: NodeMetadataPermissionsResponse | null;
    }>;
  };
}

export interface ObjectForEditing {
  objectDetails: NodeObjectWithMetadata;
  profiles: ProfileData[];
}

export async function getObjectForEditing(
  params: GetObjectForEditingParams
): Promise<ObjectForEditing> {
  const { objectKind, ...apiParams } = params;
  const result = await getObjectForEditingFromApi(apiParams);

  const data = result.data as ObjectForEditingResponse | null;
  const edge = data?.[objectKind]?.edges?.[0];
  const objectResponse = edge?.node ?? null;

  if (!objectResponse) {
    throw new Error("No object details found.");
  }

  const objectDetails = mapToNodeObjectWithMetadata({
    node: objectResponse,
    nodeMetadata: edge?.node_metadata ?? null,
  });

  const profiles: ProfileData[] =
    objectResponse.profiles?.edges
      ?.map((edge) => edge?.node)
      .filter((node): node is ProfileData => node != null) ?? [];

  return { objectDetails, profiles };
}
