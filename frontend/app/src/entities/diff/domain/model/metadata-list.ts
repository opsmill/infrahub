export type MetadataListType =
  | "owners"
  | "sources"
  /** The owners that a profile or an object template gives to the objects it applies to. */
  | "given_owners";

export type MetadataListPlace =
  | { on: "object"; list: MetadataListType }
  | { on: "field"; field: string; list: MetadataListType };

export const OBJECT_METADATA_FIELDS: Record<string, MetadataListType> = {
  node_metadata__owners: "owners",
  node_metadata__sources: "sources",
  node_metadata__target_owners: "given_owners",
};

export const FIELD_METADATA_SUFFIXES: Array<{ suffix: string; list: MetadataListType }> = [
  { suffix: "__target_owners", list: "given_owners" },
  { suffix: "__owners", list: "owners" },
  { suffix: "__sources", list: "sources" },
];

export const DELETED_ITEM_LABELS = {
  owners: "deleted owner",
  sources: "deleted source",
  given_owners: "deleted owner",
} as const satisfies Record<MetadataListType, string>;

export interface MetadataListItem {
  id: string;
  /** Null when the diff gives no label for this item. */
  label: string | null;
}

export type MetadataListEnd =
  /** The owners are inherited, or there are no sources, or nothing is given. */
  | { state: "unset" }
  /** "No owner" was set. */
  | { state: "empty" }
  | { state: "items"; items: MetadataListItem[] }
  /** The diff gives labels that cannot be matched to the items, such as a label that holds the separator. */
  | { state: "unmatched-labels"; ids: string[]; labels: string };

export type MetadataItemChange = "added" | "removed" | null;

export interface ChangedMetadataListItem extends MetadataListItem {
  change: MetadataItemChange;
}
