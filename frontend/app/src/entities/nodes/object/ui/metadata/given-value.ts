import type {
  DataLineage,
  MetadataNodes,
  Ownership,
} from "@/entities/nodes/object/domain/model/node-metadata";

/** What a profile or an object template gives to its nodes, for their owners or for their sources. */
export type GivenValue =
  | { status: "inherited" }
  | { status: "none" }
  | { status: "set"; nodes: MetadataNodes; count: number };

export interface GivenLineage {
  owners: GivenValue;
  sources: GivenValue;
}

/** Returns null where owners do not apply, so there is nothing to give. */
export function toGivenLineage({ ownership, sources }: DataLineage): GivenLineage | null {
  if (!ownership) return null;

  return { owners: toGivenOwners(ownership), sources: toGivenSources(sources) };
}

function toGivenOwners(ownership: Ownership): GivenValue {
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
function toGivenSources(sources: MetadataNodes): GivenValue {
  const given = toSetValue(sources);

  return given.count > 0 ? given : { status: "none" };
}

function toSetValue(nodes: MetadataNodes) {
  return {
    status: "set",
    nodes,
    count: nodes.nodes.length + nodes.deletedIds.length,
  } as const;
}
