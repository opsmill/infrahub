import type { GENERATOR_DEFINITION_KIND } from "@/entities/generators/domain/model/generator";

export type TargetingDefinitionKind = typeof GENERATOR_DEFINITION_KIND;

export interface NodeTargetingDefinition {
  id: string;
  label: string;
  groupId: string;
  groupLabel: string;
  isMember: boolean;
}
