import type { NodeCore } from "@/entities/nodes/object/domain/model/node";

export interface NodeMetadataDates {
  created_at: string | null;
  created_by: NodeCore | null;
  updated_at: string | null;
  updated_by: NodeCore | null;
}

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
export interface NodeMetadata extends NodeMetadataDates {
  ownership: Ownership | null;
  sources: MetadataNodes;
}
