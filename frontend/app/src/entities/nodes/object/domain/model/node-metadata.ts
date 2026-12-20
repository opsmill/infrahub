import type { NodeCore } from "@/entities/nodes/object/domain/model/node";

export interface NodeMetadataDates {
  created_at: string | null;
  created_by: NodeCore | null;
  updated_at: string | null;
  updated_by: NodeCore | null;
}

export interface MetadataNodes {
  nodes: NodeCore[];
  deletedIds: string[];
}

export type Ownership =
  | { status: "not-set" }
  | { status: "no-owner"; origin: OwnershipOrigin }
  | { status: "has-owners"; origin: OwnershipOrigin; owners: MetadataNodes };

export type OwnershipOrigin =
  | { from: "self" }
  | { from: "object" }
  | {
      from: "profile" | "template" | "parent";
      /** Null when that profile, template or parent was deleted. */
      node: NodeCore | null;
    };

export interface DataLineage {
  // Null where owners do not apply, such as on a branch.
  ownership: Ownership | null;
  sources: MetadataNodes;
}

export interface NodeMetadata extends NodeMetadataDates, DataLineage {}

export interface TargetLineage {
  object: DataLineage;
  fields: Record<string, DataLineage>;
}
