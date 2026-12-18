/** A list of owners or sources that changed in the diff. */
export type MetadataListType =
  | "owners"
  | "sources"
  /** The owners that a profile or an object template gives to the objects it applies to. */
  | "given_owners";

/** Where a changed list sits: on the object itself, or on one of its attributes or relationships. */
export type MetadataListPlace =
  | { on: "object"; list: MetadataListType }
  | { on: "field"; field: string; list: MetadataListType };

/** The reserved field names that the diff shows the lists of an object under. */
export const OBJECT_METADATA_FIELDS: Record<string, MetadataListType> = {
  node_metadata__owners: "owners",
  node_metadata__sources: "sources",
  node_metadata__target_owners: "given_owners",
};

/** The suffixes of the reserved field names that the diff shows the lists of a relationship, or the owners given to a field, under. */
export const FIELD_METADATA_SUFFIXES: Array<{ suffix: string; list: MetadataListType }> = [
  { suffix: "__target_owners", list: "given_owners" },
  { suffix: "__owners", list: "owners" },
  { suffix: "__sources", list: "sources" },
];

/** The labels that the diff gives in place of an owner or a source that no longer exists. */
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

/** One end of a changed list, as the diff sends it. */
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
