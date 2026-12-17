import type { NodeCore, NodeMetadata } from "@/entities/nodes/object/domain/model/node";

export interface MetadataNodes {
  nodes: NodeCore[];
  deletedCount: number;
}

export type Ownership =
  | { status: "not-set" }
  | { status: "no-owner"; origin: OwnershipOrigin }
  | { status: "owners"; origin: OwnershipOrigin; owners: MetadataNodes };

export type OwnershipOrigin =
  | { from: "self" }
  | {
      from: "profile" | "template" | "parent";
      /** Null when that profile, template or parent was deleted. */
      node: NodeCore | null;
    };

/** `ownership` is null for a node that cannot have owners or sources, such as a branch. */
export interface NodeMetadataWithOwners extends NodeMetadata {
  ownership: Ownership | null;
  sources: MetadataNodes;
}
