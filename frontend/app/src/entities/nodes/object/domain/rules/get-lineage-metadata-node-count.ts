import type { LineageMetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";

export function getLineageMetadataNodeCount({ nodes, deletedIds }: LineageMetadataNodes) {
  return nodes.length + deletedIds.length;
}
