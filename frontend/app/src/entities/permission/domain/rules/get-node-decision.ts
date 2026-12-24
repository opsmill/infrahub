import type {
  NodePermissionAction,
  Permission,
  PermissionDecision,
} from "@/entities/permission/domain/model/permission";

interface GetNodeDecisionParams {
  permission: Permission;
  action: NodePermissionAction;
}

export function getNodeDecision({ permission, action }: GetNodeDecisionParams): PermissionDecision {
  return permission.node?.[action] ?? permission[action];
}
