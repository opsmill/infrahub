import type {
  DiffAttribute,
  DiffConflict,
  DiffNode,
  DiffProperty,
  DiffRelationship,
  DiffRelationshipElement,
} from "./diff-node";

export const METADATA_KINDS = ["owners", "sources", "target_owners", "target_sources"] as const;
export type MetadataListKind = (typeof METADATA_KINDS)[number];

export interface MetadataItem {
  id: string;
  label: string;
  isDeleted: boolean;
}

export type MetadataValue =
  | { state: "unset" }
  | { state: "unavailable"; label: string | null }
  | { state: "unmatched-labels"; ids: string[]; labels: string }
  | { state: "items"; items: MetadataItem[] };

export interface MetadataListChange {
  kind: MetadataListKind;
  previous: MetadataValue;
  next: MetadataValue;
  attributePath: string | null;
  propertyPath: string | null;
  conflict: (Pick<DiffConflict, "uuid" | "selected_branch"> & { base: MetadataValue }) | null;
}

type WithMetadata<T> = Omit<T, "properties"> & {
  properties: DiffProperty[];
  metadata: MetadataListChange[];
};

export type DiffPeer = WithMetadata<DiffRelationshipElement>;
export type DiffTreeRelationship = Omit<DiffRelationship, "elements"> & { elements: DiffPeer[] };

export interface DiffTreeFields {
  attributes: WithMetadata<DiffAttribute>[];
  relationships: DiffTreeRelationship[];
  metadata: MetadataListChange[];
  fieldMetadata: { name: string; metadata: MetadataListChange[] }[];
}

export type DiffTreeNode = Omit<DiffNode, "attributes" | "relationships"> & DiffTreeFields;
