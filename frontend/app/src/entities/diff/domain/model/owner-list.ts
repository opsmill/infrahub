export type OwnerListType =
  | "owners"
  | "sources"
  // The owners that a profile or an object template gives to the objects it applies to.
  | "given_owners";

export type OwnerListPlace =
  | { on: "object"; list: OwnerListType }
  | { on: "field"; field: string; list: OwnerListType };

export const OBJECT_LIST_FIELDS: Record<string, OwnerListType> = {
  node_metadata__owners: "owners",
  node_metadata__sources: "sources",
  node_metadata__target_owners: "given_owners",
};

export const FIELD_LIST_SUFFIXES: Array<{ suffix: string; list: OwnerListType }> = [
  { suffix: "__target_owners", list: "given_owners" },
  { suffix: "__owners", list: "owners" },
  { suffix: "__sources", list: "sources" },
];

export const DELETED_ITEM_LABELS: Record<OwnerListType, string> = {
  owners: "deleted owner",
  sources: "deleted source",
  given_owners: "deleted owner",
};

// One end of a list, as the diff sends it.
export interface OwnerListValue {
  value: string | null | undefined;
  label?: string | null;
}

export interface OwnerItem {
  id: string;
  label: string;
  isDeleted: boolean;
  // Set in the branch column only, when both columns hold a list.
  change: "added" | "removed" | null;
}

// What one column of a list row shows.
export type ListColumn =
  | { state: "inherited" }
  | { state: "no-owner" }
  | { state: "no-sources" }
  | { state: "not-given" }
  | { state: "items"; items: OwnerItem[] }
  // The diff gives labels that cannot be matched to the items, such as a label that holds the separator.
  | { state: "unmatched-labels"; labels: string }
  // An update that keeps the same items changes what the list does not show: it is no longer a copy of a template.
  | { state: "no-longer-copied"; list: OwnerListType };
