import type { PermissionDecisionData } from "@/entities/permission/domain/model/permission";

export function allowsEditInDefaultBranch(decision: PermissionDecisionData): boolean {
  return decision === "ALLOW" || decision === "ALLOW_DEFAULT";
}
