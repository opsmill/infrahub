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
  const fields = permission.node?.fields;
  if (fields && Object.hasOwn(fields, fieldName)) return fields[fieldName]!;
  return getNodeDecision({ permission, action: "update" });
}
