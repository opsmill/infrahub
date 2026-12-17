import type { DecisionOption } from "@/entities/role-manager/domain/use-cases/get-decision-options";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

export type AttributeFilterDefinition = {
  type: "attribute";
  schema: AttributeSchema;
  /** The request matches the whole value instead of a part of it, so the condition reads "is". */
  isExactMatch?: boolean;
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
  | MetadataUserFilterDefinition;
