import type { ConflictSelection } from "@/shared/api/graphql/generated/types";

export const DIFF_STATUS = {
  ADDED: "ADDED",
  REMOVED: "REMOVED",
  UPDATED: "UPDATED",
  CONFLICT: "CONFLICT",
  UNCHANGED: "UNCHANGED",
} as const;

export type DiffStatus = (typeof DIFF_STATUS)[keyof typeof DIFF_STATUS];

export type DiffConflict = {
  base_branch_action: DiffStatus;
  base_branch_changed_at: unknown;
  base_branch_value: string | null;
  base_branch_label?: string | null;
  diff_branch_action: DiffStatus;
  diff_branch_changed_at: unknown;
  diff_branch_value: string | null;
  diff_branch_label?: string | null;
  uuid: string;
  selected_branch?: ConflictSelection | null;
};

export type DiffProperty = {
  last_changed_at: unknown;
  conflict: DiffConflict | null;
  new_value: string | null;
  new_label?: string | null;
  previous_value: string | null;
  previous_label?: string | null;
  property_type: string;
  path_identifier: string | null;
  status: DiffStatus;
};

export type DiffAttribute = {
  uuid?: string;
  name: string;
  properties: Array<DiffProperty> | null;
  path_identifier: string | null;
  contains_conflict: boolean;
  conflict: DiffConflict | null;
};

export type DiffRelationshipElement = {
  peer_id: string;
  peer_label: string | null;
  properties: Array<DiffProperty> | null;
  status: DiffStatus;
  path_identifier: string;
  conflict: DiffConflict | null;
  contains_conflict: boolean;
};

export type DiffRelationship = {
  uuid?: string;
  name: string;
  label: string | null;
  cardinality: "ONE" | "MANY";
  elements: Array<DiffRelationshipElement>;
  path_identifier: string | null;
  contains_conflict: boolean;
};

export type DiffNode = {
  attributes: Array<DiffAttribute>;
  conflict: DiffConflict | null;
  contains_conflict: boolean;
  kind: string;
  label: string;
  last_changed_at?: unknown;
  num_added?: number;
  num_conflicts?: number;
  num_removed?: number;
  num_updated?: number;
  parent?: {
    kind?: string | null;
    relationship_name?: string | null;
    uuid: string;
  } | null;
  path_identifier: string;
  relationships: Array<DiffRelationship>;
  status: DiffStatus;
  uuid: string;
};
