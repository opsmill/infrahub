import type { DataLineage } from "@/entities/nodes/object/domain/model/node-metadata";

/** "No owner" counts as given, because it replaces the owners that the node would inherit. */
export function givesOwnersOrSources({ ownership, sources }: DataLineage): boolean {
  const givesOwners = !!ownership && ownership.status !== "not-set";
  const givesSources = sources.nodes.length + sources.deletedIds.length > 0;

  return givesOwners || givesSources;
}
