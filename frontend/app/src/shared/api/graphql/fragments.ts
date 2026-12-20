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

const ownershipFragment = {
  origin: true,
  origin_node: metadataNodeFragment,
  owners: metadataNodeFragment,
} as const;

export const dataLineageFragment = {
  ownership: ownershipFragment,
  sources: metadataNodeFragment,
} as const;

export const targetLineageFragment = {
  target_ownership: ownershipFragment,
  target_sources: metadataNodeFragment,
  target_field_ownership: { field: true, ownership: ownershipFragment },
  target_field_sources: { field: true, sources: metadataNodeFragment },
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
