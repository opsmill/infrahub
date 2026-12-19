export const nodeCoreFragment = {
  id: true,
  display_label: true,
  hfid: true,
  __typename: true,
} as const;

const metadataNodeFragment = {
  id: true,
  kind: true,
  display_label: true,
  hfid: true,
  is_deleted: true,
} as const;

export const dataLineageFragment = {
  ownership: {
    origin: true,
    origin_node: metadataNodeFragment,
    owners: metadataNodeFragment,
  },
  sources: metadataNodeFragment,
} as const;

export const nodeMetadataFragment = {
  node_metadata: {
    created_at: true,
    created_by: nodeCoreFragment,
    updated_at: true,
    updated_by: nodeCoreFragment,
    ...dataLineageFragment,
  },
} as const;
