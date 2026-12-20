export const LINEAGE_FILTER_KEYS = ["owner", "source"] as const;

/** Whether a filter reads the owners or the sources, of a node or of one of its fields. */
export type LineageFilterKey = (typeof LINEAGE_FILTER_KEYS)[number];

/** The generic whose nodes a filter offers as owners or as sources. */
export const LINEAGE_FILTER_PEERS: Record<LineageFilterKey, string> = {
  owner: "LineageOwner",
  source: "LineageSource",
};
