import type {
  DiffAttribute,
  DiffConflict,
  DiffNode,
  DiffProperty,
  DiffRelationship,
  DiffRelationshipElement,
} from "./diff-node";

export const LINEAGE_METADATA_PROPERTIES = [
  "owners",
  "sources",
  "target_owners",
  "target_sources",
] as const;
export type LineageMetadataProperty = (typeof LINEAGE_METADATA_PROPERTIES)[number];

export interface DiffLineageMetadataItem {
  id: string;
  label: string;
  isDeleted: boolean;
}

export type DiffLineageMetadataValue =
  | { state: "unset" }
  | { state: "unavailable"; label: string | null }
  | { state: "unmatched-labels"; ids: string[]; labels: string }
  | { state: "items"; items: DiffLineageMetadataItem[] };

export interface DiffLineageMetadataChange {
  lineageMetadataProperty: LineageMetadataProperty;
  previous: DiffLineageMetadataValue;
  next: DiffLineageMetadataValue;
  attributePath: string | null;
  propertyPath: string | null;
  conflict:
    | (Pick<DiffConflict, "uuid" | "selected_branch"> & { base: DiffLineageMetadataValue })
    | null;
}

type WithLineageMetadata<T> = Omit<T, "properties"> & {
  properties: DiffProperty[];
  metadata: DiffLineageMetadataChange[];
};

export type DiffPeer = WithLineageMetadata<DiffRelationshipElement>;
export type DiffTreeRelationship = Omit<DiffRelationship, "elements"> & { elements: DiffPeer[] };

export interface DiffTreeFields {
  attributes: WithLineageMetadata<DiffAttribute>[];
  relationships: DiffTreeRelationship[];
  metadata: DiffLineageMetadataChange[];
  fieldMetadata: { name: string; metadata: DiffLineageMetadataChange[] }[];
}

export type DiffTreeNode = Omit<DiffNode, "attributes" | "relationships"> & DiffTreeFields;
