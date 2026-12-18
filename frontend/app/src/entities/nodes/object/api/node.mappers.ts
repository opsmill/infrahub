import * as R from "remeda";

import type {
  NodeAttributeWithMetadataResponse,
  NodeObjectWithMetadataResponse,
} from "@/entities/nodes/object/api/get-object-from-api";
import { toDataLineage } from "@/entities/nodes/object/api/node-metadata.mappers";
import type {
  NodeAttributeWithMetadata,
  NodeObjectWithMetadata,
} from "@/entities/nodes/object/domain/model/node";

type NodeFieldResponse = NodeObjectWithMetadataResponse[string];

// Only attributes carry `ownership` in a request with metadata: relationships carry `properties`.
function isNodeAttributeWithMetadataResponse(
  field: NodeFieldResponse
): field is NodeAttributeWithMetadataResponse {
  return typeof field === "object" && field !== null && "ownership" in field;
}

function toNodeAttributeWithMetadata({
  ownership,
  sources,
  ...attribute
}: NodeAttributeWithMetadataResponse): NodeAttributeWithMetadata {
  return { ...attribute, ...toDataLineage({ ownership, sources }) };
}

function toNodeField(field: NodeFieldResponse) {
  if (isNodeAttributeWithMetadataResponse(field)) return toNodeAttributeWithMetadata(field);

  return field;
}

export function mapToNodeObjectWithMetadata(
  node: NodeObjectWithMetadataResponse
): NodeObjectWithMetadata {
  const { id, hfid, display_label, __typename } = node;

  return { ...R.mapValues(node, toNodeField), id, hfid, display_label, __typename };
}
