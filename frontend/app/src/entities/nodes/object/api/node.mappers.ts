import * as R from "remeda";

import type { DataLineageResponse } from "@/entities/nodes/object/api/get-node-metadata-from-api";
import type {
  NodeMetadataPermissionsResponse,
  NodeObjectWithMetadataResponse,
} from "@/entities/nodes/object/api/get-object-from-api";
import { toDataLineage } from "@/entities/nodes/object/api/node-metadata.mappers";
import type {
  FieldPermissions,
  NodeObjectWithMetadata,
} from "@/entities/nodes/object/domain/model/node";

type NodeFieldResponse = NodeObjectWithMetadataResponse[string];

type NodeFieldWithDataLineageResponse = Extract<NodeFieldResponse, DataLineageResponse>;

// Attributes and relationships carry `ownership` in a request with metadata.
function hasDataLineage(field: NodeFieldResponse): field is NodeFieldWithDataLineageResponse {
  return typeof field === "object" && field !== null && "ownership" in field;
}

function toNodeField(field: NodeFieldResponse, { permissions }: FieldPermissions) {
  if (!hasDataLineage(field)) return field;

  const { ownership, sources, ...rest } = field;
  return { ...rest, ...toDataLineage({ ownership, sources }), permissions };
}

interface MapToNodeObjectWithMetadataParams {
  node: NodeObjectWithMetadataResponse;
  nodeMetadata: NodeMetadataPermissionsResponse | null;
}

export function mapToNodeObjectWithMetadata({
  node,
  nodeMetadata,
}: MapToNodeObjectWithMetadataParams): NodeObjectWithMetadata {
  const { id, hfid, display_label, __typename } = node;
  const editPermissions = new Map(
    nodeMetadata?.permissions?.fields.map(({ field, update }) => [field, update])
  );

  const fields = R.mapValues(node, (field, name) => {
    const editPermission = editPermissions.get(name);
    return toNodeField(field, { permissions: editPermission ? { edit: editPermission } : null });
  });

  return { ...fields, id, hfid, display_label, __typename };
}
