import * as R from "remeda";

import type { DataLineageResponse } from "@/entities/nodes/object/api/get-node-metadata-from-api";
import type { NodeObjectWithMetadataResponse } from "@/entities/nodes/object/api/get-object-from-api";
import { toDataLineage } from "@/entities/nodes/object/api/node-metadata.mappers";
import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";

type NodeFieldResponse = NodeObjectWithMetadataResponse[string];

type NodeFieldWithDataLineageResponse = Extract<NodeFieldResponse, DataLineageResponse>;

// Attributes and relationships carry `ownership` in a request with metadata.
function hasDataLineage(field: NodeFieldResponse): field is NodeFieldWithDataLineageResponse {
  return typeof field === "object" && field !== null && "ownership" in field;
}

function toNodeField(field: NodeFieldResponse) {
  if (!hasDataLineage(field)) return field;

  const { ownership, sources, ...rest } = field;
  return { ...rest, ...toDataLineage({ ownership, sources }) };
}

export function mapToNodeObjectWithMetadata(
  node: NodeObjectWithMetadataResponse
): NodeObjectWithMetadata {
  const { id, hfid, display_label, __typename } = node;

  return { ...R.mapValues(node, toNodeField), id, hfid, display_label, __typename };
}
