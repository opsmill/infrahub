import type { Permission, PermissionDecision } from "@/entities/permission/domain/model/permission";
import { getNodeDecision } from "@/entities/permission/domain/rules/get-node-decision";

interface GetFieldDecisionParams {
  permission: Permission;
  fieldName: string;
}

export function getFieldDecision({
  permission,
  fieldName,
}: GetFieldDecisionParams): PermissionDecision {
  return permission.node?.fields[fieldName] ?? getNodeDecision({ permission, action: "update" });
}
