export const LINEAGE_METADATA_FILTER_KEYS = ["owner", "source"] as const;

/** Whether a filter reads the owners or the sources, of a node or of one of its fields. */
export type LineageMetadataFilterKey = (typeof LINEAGE_METADATA_FILTER_KEYS)[number];

/** The generic whose nodes a filter offers as owners or as sources. */
export const LINEAGE_METADATA_FILTER_PEERS: Record<LineageMetadataFilterKey, string> = {
  owner: "LineageOwner",
  source: "LineageSource",
};
