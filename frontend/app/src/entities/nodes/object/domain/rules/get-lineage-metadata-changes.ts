import * as R from "remeda";

import type {
  EditableLineageMetadata,
  EditableOwners,
  LineageMetadataChanges,
  LineageMetadataNodes,
} from "@/entities/nodes/object/domain/model/node-metadata";

export function getLineageMetadataChanges(
  initial: EditableLineageMetadata | undefined,
  current: EditableLineageMetadata | undefined
): LineageMetadataChanges {
  if (!current) return { owners: false, sources: false };
  if (!initial) return { owners: true, sources: true };
  return {
    owners: !isSameOwners(initial.owners, current.owners),
    sources: !isSameNodes(initial.sources, current.sources),
  };
}

function isSameOwners(left: EditableOwners, right: EditableOwners) {
  if (left.status !== right.status) return false;
  if (left.status !== "has-owners" || right.status !== "has-owners") return true;
  return isSameNodes(left.owners, right.owners);
}

function isSameNodes(left: LineageMetadataNodes, right: LineageMetadataNodes) {
  const idsOf = (nodes: LineageMetadataNodes) =>
    [...nodes.nodes.map((node) => node.id), ...nodes.deletedIds].sort();
  return R.isDeepEqual(idsOf(left), idsOf(right));
}
