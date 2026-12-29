import type {
  LineageMetadata,
  LineageMetadataNodes,
  Ownership,
} from "@/entities/nodes/object/domain/model/node-metadata";
import { getLineageMetadataNodeCount } from "@/entities/nodes/object/domain/rules/get-lineage-metadata-node-count";

/** What a profile or an object template gives to its nodes, for their owners or for their sources. */
export type TargetLineageMetadataValue =
  | { status: "inherited" }
  | { status: "none" }
  | { status: "set"; nodes: LineageMetadataNodes; count: number };

export interface TargetLineageMetadataSummary {
  owners: TargetLineageMetadataValue;
  sources: TargetLineageMetadataValue;
}

/** Returns null where owners do not apply, so there is nothing to give. */
export function toTargetLineageMetadataSummary({
  ownership,
  sources,
}: LineageMetadata): TargetLineageMetadataSummary | null {
  if (!ownership) return null;

  return { owners: toTargetOwnersValue(ownership), sources: toTargetSourcesValue(sources) };
}

function toTargetOwnersValue(ownership: Ownership): TargetLineageMetadataValue {
  switch (ownership.status) {
    case "not-set":
      return { status: "inherited" };
    case "no-owner":
      return { status: "none" };
    case "has-owners":
      return toSetValue(ownership.owners);
  }
}

// A list of given sources has no inherited state: an empty list gives no source.
function toTargetSourcesValue(sources: LineageMetadataNodes): TargetLineageMetadataValue {
  const given = toSetValue(sources);

  return given.count > 0 ? given : { status: "none" };
}

function toSetValue(nodes: LineageMetadataNodes) {
  return {
    status: "set",
    nodes,
    count: getLineageMetadataNodeCount(nodes),
  } as const;
}
