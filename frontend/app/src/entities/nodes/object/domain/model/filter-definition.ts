import type { LineageMetadataFilterKey } from "@/entities/nodes/filters/domain/model/lineage-metadata-filter";
import type { DecisionOption } from "@/entities/role-manager/domain/use-cases/get-decision-options";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

export type AttributeFilterDefinition = {
  type: "attribute";
  schema: AttributeSchema;
  /** The request matches the whole value instead of a part of it, so the condition reads "is". */
  isExactMatch?: boolean;
  /** The request can filter on the owner and on the source of the attribute. */
  hasLineageMetadataFilters?: boolean;
};

export type RelationshipFilterDefinition = {
  type: "relationship";
  schema: RelationshipSchema;
};

export type MetadataDateFilterDefinition = {
  type: "metadata-date";
  name: string;
  label: string;
};

export type MetadataUserFilterDefinition = {
  type: "metadata-user";
  name: string;
  label: string;
  peer: string;
};

export type LineageMetadataFilterDefinition = {
  type: "lineage-metadata";
  name: string;
  label: string;
  lineageMetadataKey: LineageMetadataFilterKey;
};

export type PermissionDecisionFilterDefinition = {
  type: "permission-decision";
  schema: AttributeSchema;
  options: DecisionOption[];
};

export type PermissionAppliesToFilterDefinition = {
  type: "permission-applies-to";
  schema: AttributeSchema;
};

export type FilterDefinition =
  | AttributeFilterDefinition
  | RelationshipFilterDefinition
  | PermissionDecisionFilterDefinition
  | PermissionAppliesToFilterDefinition
  | MetadataDateFilterDefinition
  | MetadataUserFilterDefinition
  | LineageMetadataFilterDefinition;
