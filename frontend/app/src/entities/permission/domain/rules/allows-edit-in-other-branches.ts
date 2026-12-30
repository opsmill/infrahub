import type { PermissionDecisionData } from "@/entities/permission/domain/model/permission";

export function allowsEditInOtherBranches(decision: PermissionDecisionData): boolean {
  return decision === "ALLOW" || decision === "ALLOW_OTHER";
}
