import type { ContextParams } from "@/shared/api/types";

import type {
  LineageMetadataResponse,
  TargetLineageMetadataResponse,
} from "@/entities/nodes/object/api/get-node-metadata-from-api";
import { getObjectForEditingFromApi } from "@/entities/nodes/object/api/get-object-for-editing-from-api";
import type {
  NodeMetadataPermissionsResponse,
  NodeObjectWithMetadataResponse,
} from "@/entities/nodes/object/api/get-object-from-api";
import { mapToNodeObjectWithMetadata } from "@/entities/nodes/object/api/node.mappers";
import {
  toLineageMetadata,
  toTargetLineageMetadata,
} from "@/entities/nodes/object/api/node-metadata.mappers";
import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import type {
  LineageMetadata,
  TargetLineageMetadata,
} from "@/entities/nodes/object/domain/model/node-metadata";
import type { ProfileData } from "@/entities/nodes/profiles/domain/model/profile";
import type { NodeSchema, ProfileSchema } from "@/entities/schema/domain/model/schema";
import { isProfileOrTemplateSchema } from "@/entities/schema/domain/rules/is-profile-or-template-schema";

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
      node_metadata:
        | (NodeMetadataPermissionsResponse &
            LineageMetadataResponse &
            TargetLineageMetadataResponse)
        | null;
    }>;
  };
}

export interface ObjectForEditing {
  objectDetails: NodeObjectWithMetadata;
  objectLineageMetadata: LineageMetadata | null;
  targetLineageMetadata: TargetLineageMetadata | null;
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

  const nodeMetadata = edge?.node_metadata ?? null;
  const objectLineageMetadata = nodeMetadata ? toLineageMetadata(nodeMetadata) : null;
  const targetLineageMetadata =
    nodeMetadata && isProfileOrTemplateSchema(params.schema)
      ? toTargetLineageMetadata(nodeMetadata)
      : null;

  return { objectDetails, objectLineageMetadata, targetLineageMetadata, profiles };
}
