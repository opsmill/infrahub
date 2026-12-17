import type { CHECK_DEFINITION_KIND } from "@/entities/checks/domain/model/check-definition";
import type { GENERATOR_DEFINITION_KIND } from "@/entities/generators/domain/model/generator";

export type TargetingDefinitionKind =
  | typeof GENERATOR_DEFINITION_KIND
  | typeof CHECK_DEFINITION_KIND;

export interface NodeTargetingDefinition {
  id: string;
  label: string;
  groupId: string;
  groupLabel: string;
  isMember: boolean;
}
