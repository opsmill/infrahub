import type { DistributiveOmit } from "@/shared/utils/types";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";

export interface UserTimestampMetadata {
  created_at: string | null;
  created_by: NodeCore | null;
  updated_at: string | null;
  updated_by: NodeCore | null;
}

export interface LineageMetadataNodes {
  nodes: NodeCore[];
  deletedIds: string[];
}

export const EMPTY_LINEAGE_METADATA_NODES: LineageMetadataNodes = { nodes: [], deletedIds: [] };

export type Ownership =
  | { status: "not-set" }
  | { status: "no-owner"; origin: OwnershipOrigin }
  | { status: "has-owners"; origin: OwnershipOrigin; owners: LineageMetadataNodes };

export type EditableOwners = DistributiveOmit<Ownership, "origin">;
export interface EditableLineageMetadata {
  owners: EditableOwners;
  sources: LineageMetadataNodes;
}

export interface LineageMetadataChanges {
  owners: boolean;
  sources: boolean;
}

export type OwnershipOrigin =
  | { from: "self" }
  | { from: "object" }
  | {
      from: "profile" | "template" | "parent";
      /** Null when that profile, template or parent was deleted. */
      node: NodeCore | null;
    };

export interface LineageMetadata {
  // Null where owners do not apply, such as on a branch.
  ownership: Ownership | null;
  sources: LineageMetadataNodes;
}

export interface NodeMetadata extends UserTimestampMetadata, LineageMetadata {}

export interface TargetLineageMetadata {
  object: LineageMetadata;
  fields: Record<string, LineageMetadata>;
}
