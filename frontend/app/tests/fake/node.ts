import type { MetadataNodeResponse } from "../../src/entities/nodes/object/api/get-node-metadata-from-api";
import type { FieldPermissions, NodeCore } from "../../src/entities/nodes/object/domain/model/node";
import type { LineageMetadata } from "../../src/entities/nodes/object/domain/model/node-metadata";
import type { RelationshipNode } from "../../src/entities/nodes/relationships/domain/model/relationships";
import type {
  NodeAttributeWithMetadata,
  NodeRelationshipOneWithMetadata,
} from "../../src/entities/nodes/types";

export const generateLineageMetadata = (overrides?: Partial<LineageMetadata>): LineageMetadata => ({
  ownership: null,
  sources: { nodes: [], deletedIds: [] },
  ...overrides,
});

export const generateFieldMetadata = (
  overrides?: Partial<LineageMetadata & FieldPermissions>
): LineageMetadata & FieldPermissions => ({
  ...generateLineageMetadata(),
  permissions: null,
  ...overrides,
});

export const generateNodeAttributeWithMetadata = (
  overrides?: Partial<NodeAttributeWithMetadata>
): NodeAttributeWithMetadata => ({
  value: "test-value",
  updated_at: "2024-01-01T00:00:00Z",
  updated_by: null,
  is_default: false,
  is_from_profile: false,
  is_visible: true,
  source: null,
  owner: null,
  ...generateFieldMetadata(),
  ...overrides,
});

export const generateRelationshipNode = (
  overrides?: Partial<RelationshipNode>
): RelationshipNode => {
  return {
    id: "test-relationship-id",
    display_label: "Test Relationship",
    __typename: "RelationshipNode",
    ...overrides,
  };
};

export const generateRelationshipNodeWithMetadata = (
  overrides?: Partial<NodeRelationshipOneWithMetadata>
): NodeRelationshipOneWithMetadata => ({
  node: {
    id: "related-node-1",
    display_label: "Related Node",
    __typename: "TestPeer",
  },
  properties: {
    updated_at: "2024-01-01T00:00:00Z",
    source: null,
    owner: null,
  },
  ...generateFieldMetadata(),
  ...overrides,
});

export const generateMetadataNode = (
  overrides?: Partial<MetadataNodeResponse>
): MetadataNodeResponse => ({
  id: "group-netops",
  kind: "CoreAccountGroup",
  display_label: "NetOps",
  hfid: null,
  is_deleted: false,
  ...overrides,
});

export const generateDeletedMetadataNode = (
  overrides?: Partial<MetadataNodeResponse>
): MetadataNodeResponse => ({
  id: "deleted-node",
  kind: null,
  display_label: null,
  hfid: null,
  is_deleted: true,
  ...overrides,
});

export const generateNodeCore = (overrides?: Partial<NodeCore>): NodeCore => ({
  id: "group-netops",
  display_label: "NetOps",
  __typename: "CoreAccountGroup",
  ...overrides,
});

export const generateOwnersLineageMetadata = (
  owners: NodeCore[],
  overrides?: Partial<LineageMetadata>
): LineageMetadata =>
  generateLineageMetadata({
    ownership: {
      status: "has-owners",
      origin: { from: "self" },
      owners: { nodes: owners, deletedIds: [] },
    },
    ...overrides,
  });
