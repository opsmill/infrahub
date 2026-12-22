import type { components } from "@/shared/api/rest/types.generated";

import type { LineageMetadata } from "@/entities/nodes/object/domain/model/node-metadata";
import type { PermissionDecisionData } from "@/entities/permission/domain/model/permission";

// https://docs.infrahub.app/reference/schema/relationship/#kind
export type RelationshipKind = components["schemas"]["RelationshipKind"];

export interface NodeCore {
  id: string;
  hfid?: string[] | null;
  display_label?: string | null;
  __typename: string;
}

export interface NodeAttribute<T = string | number | boolean | string[] | null> {
  value: T;
}

export interface NodeAttributeMetadata {
  updated_at: string;
  updated_by: NodeCore | null;
  is_default: boolean;
  is_from_profile: boolean;
  is_visible: boolean;
  source: NodeCore | null;
  owner: NodeCore | null;
}

export interface FieldPermissions {
  permissions: { edit: PermissionDecisionData } | null;
}

export interface NodeAttributeWithMetadata
  extends NodeAttribute,
    NodeAttributeMetadata,
    LineageMetadata,
    FieldPermissions {}

export interface NodeRelationshipOne {
  node: NodeCore | null;
}

export interface NodeRelationshipMany {
  edges: Array<NodeRelationshipOne>;
}

export type NodeRelationship = NodeRelationshipOne | NodeRelationshipMany;

export interface NodeRelationshipMetadata {
  updated_at: string | null;
  source: NodeCore | null;
  owner: NodeCore | null;
}

export interface NodeRelationshipEdgeWithMetadata extends NodeRelationshipOne {
  properties: NodeRelationshipMetadata;
}

export interface NodeRelationshipOneWithMetadata
  extends NodeRelationshipEdgeWithMetadata,
    LineageMetadata,
    FieldPermissions {}

export interface NodeRelationshipManyWithMetadata
  extends NodeRelationshipMany,
    LineageMetadata,
    FieldPermissions {
  edges: Array<NodeRelationshipEdgeWithMetadata>;
}

export type NodeRelationshipWithMetadata =
  | NodeRelationshipOneWithMetadata
  | NodeRelationshipManyWithMetadata;

// Include NodeCore's value types so that `NodeCore & NodeFields` doesn't create
// an impossible intersection (e.g. `id` must be both `string` and `NodeAttribute`).
export type NodeCorePropertyValue = NodeCore[keyof NodeCore];

export type NodeFields = Record<string, NodeAttribute | NodeRelationship | NodeCorePropertyValue>;
export type NodeFieldsWithMetadata = Record<
  string,
  NodeAttributeWithMetadata | NodeRelationshipWithMetadata | NodeCorePropertyValue
>;

export type NodeObject = NodeCore & NodeFields;
export type NodeObjectWithMetadata = NodeCore & NodeFieldsWithMetadata;

export type NodeFileObject = NodeObject & {
  file_name: NodeAttribute<string>;
  file_size: NodeAttribute<number>;
  file_type: NodeAttribute<string>;
  storage_id: NodeAttribute<string>;
  checksum: NodeAttribute<string>;
};

export interface NodeCoreWithChildrenCount extends NodeCore {
  children: {
    count: number;
  };
}

export interface NodeCoreWithParent extends NodeCore {
  parent: NodeRelationshipOne;
}
