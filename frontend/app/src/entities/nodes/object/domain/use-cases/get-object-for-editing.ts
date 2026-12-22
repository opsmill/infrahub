import type { ContextParams } from "@/shared/api/types";

import type {
  LineageMetadataResponse,
  TargetLineageMetadataResponse,
} from "@/entities/nodes/object/api/get-node-metadata-from-api";
import { getObjectForEditingFromApi } from "@/entities/nodes/object/api/get-object-for-editing-from-api";
import type { NodeObjectWithMetadataResponse } from "@/entities/nodes/object/api/get-object-from-api";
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
import { getEditSelection } from "@/entities/nodes/object/domain/rules/get-edit-selection";
import type { ProfileData } from "@/entities/nodes/profiles/domain/model/profile";
import type {
  NodePermissionData,
  ObjectMetadataPermissions,
  PermissionDecision,
  PermissionDecisionData,
} from "@/entities/permission/domain/model/permission";
import { getFieldDecision } from "@/entities/permission/domain/rules/get-field-decision";
import { getDecision, getPermission } from "@/entities/permission/domain/rules/get-permission";
import type { ModelSchema, NodeSchema, ProfileSchema } from "@/entities/schema/domain/model/schema";

export interface GetObjectForEditingParams extends ContextParams {
  schema: NodeSchema | ProfileSchema;
  objectKind: string;
  objectId: string;
  templateTarget?: ModelSchema | null;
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
        | ({
            permissions: (NodePermissionData & { hand_over: PermissionDecisionData }) | null;
          } & LineageMetadataResponse &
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
  metadataPermissions?: ObjectMetadataPermissions;
  profilesDecision?: PermissionDecision;
}

export async function getObjectForEditing(
  params: GetObjectForEditingParams
): Promise<ObjectForEditing> {
  const { objectKind, schema, templateTarget, extraRelationshipNames, ...context } = params;
  const selection = getEditSelection({ schema, templateTarget, extraRelationshipNames });
  const result = await getObjectForEditingFromApi({ schema, ...context, ...selection });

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
    nodeMetadata && selection.includeTargetMetadata ? toTargetLineageMetadata(nodeMetadata) : null;

  const profilesDecision =
    selection.includeProfiles && nodeMetadata?.permissions
      ? getFieldDecision({
          permission: getPermission(undefined, { node: nodeMetadata.permissions }),
          fieldName: "profiles",
        })
      : undefined;
  return {
    objectDetails,
    objectLineageMetadata,
    targetLineageMetadata,
    profiles,
    metadataPermissions: {
      sources: getDecision({ action: "update", decision: nodeMetadata?.permissions?.update }),
      owners: getDecision({
        action: "change ownership of",
        decision: nodeMetadata?.permissions?.hand_over,
      }),
    },
    profilesDecision,
  };
}
