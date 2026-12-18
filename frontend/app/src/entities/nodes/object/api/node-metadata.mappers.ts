import { OwnerOrigin } from "@/shared/api/graphql/generated/types";

import type {
  DataLineageResponse,
  MetadataNodeResponse,
  NodeMetadataResponse,
  OwnershipResponse,
} from "@/entities/nodes/object/api/get-node-metadata-from-api";
import type {
  DataLineage,
  MetadataNodes,
  NodeMetadata,
  Ownership,
  OwnershipOrigin,
} from "@/entities/nodes/object/domain/model/node-metadata";

function toNodeCore({ id, kind, display_label, hfid, is_deleted }: MetadataNodeResponse) {
  if (is_deleted || !kind) return null;

  return { id, display_label, hfid, __typename: kind };
}

function toMetadataNodes(metadataNodes: MetadataNodeResponse[]): MetadataNodes {
  const nodes = metadataNodes.map(toNodeCore).filter((node) => node !== null);

  return {
    nodes,
    deletedCount: metadataNodes.length - nodes.length,
  };
}

function toOrigin({ origin, origin_node }: OwnershipResponse): OwnershipOrigin | null {
  const node = origin_node && toNodeCore(origin_node);

  switch (origin) {
    case null:
      return null;
    case OwnerOrigin.SELF:
      return { from: "self" };
    case OwnerOrigin.PROFILE:
      return { from: "profile", node };
    case OwnerOrigin.TEMPLATE:
      return { from: "template", node };
    case OwnerOrigin.PARENT:
      return { from: "parent", node };
    case OwnerOrigin.OBJECT:
      throw new Error(`A node cannot take its owners from the origin ${origin}`);
  }
}

function toOwnership(ownership: OwnershipResponse): Ownership {
  const origin = toOrigin(ownership);
  if (!origin) return { status: "not-set" };
  if (ownership.owners.length === 0) return { status: "no-owner", origin };

  return { status: "owners", origin, owners: toMetadataNodes(ownership.owners) };
}

function toDataLineage({ ownership, sources }: DataLineageResponse): DataLineage {
  return { ownership: ownership && toOwnership(ownership), sources: toMetadataNodes(sources) };
}

export function mapToNodeMetadata({
  ownership,
  sources,
  ...dates
}: NodeMetadataResponse): NodeMetadata {
  return { ...dates, ...toDataLineage({ ownership, sources }) };
}
