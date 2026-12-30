import { BranchStatus } from "@/shared/api/graphql/generated/types";

import type {
  NodePermission,
  NodePermissionData,
  Permission,
  PermissionAction,
  PermissionData,
  PermissionDecision,
  PermissionDecisionData,
} from "@/entities/permission/domain/model/permission";
import { PERMISSION_ALLOW_ALL } from "@/entities/permission/domain/model/permission";
import { getMergeRestriction } from "@/entities/permission/domain/rules/get-merge-restriction";

export interface GetPermissionOptions {
  branch?: { status: BranchStatus };
  node?: NodePermissionData | null;
}

const getMessage = (action: string, decision?: PermissionDecisionData): string => {
  switch (decision) {
    case "DENY":
      return `You don't have permission to ${action} this object.`;
    case "ALLOW_DEFAULT":
      return `This action is only allowed on the default branch. Please switch to the default branch to ${action} this object.`;
    case "ALLOW_OTHER":
      return `This action is not allowed on the default branch. Please switch to a different branch to ${action} this object.`;
    default:
      return `Unable to determine permission to ${action} this object. Please contact your administrator.`;
  }
};

interface GetDecisionParams {
  action: PermissionAction | "change ownership of";
  decision?: PermissionDecisionData;
}

function getDecision({ action, decision }: GetDecisionParams): PermissionDecision {
  if (decision === "ALLOW") return { isAllowed: true };

  return { isAllowed: false, message: getMessage(action, decision) };
}

function getNodePermission(node: NodePermissionData): NodePermission {
  return {
    handOver: getDecision({ action: "change ownership of", decision: node.hand_over }),
    update: getDecision({ action: "update", decision: node.update }),
    delete: getDecision({ action: "delete", decision: node.delete }),
    fields: Object.fromEntries(
      node.fields.map(({ field, update }) => [
        field,
        getDecision({ action: "update", decision: update }),
      ])
    ),
  };
}

function getKindPermission(permission: Array<{ node: PermissionData }>): Permission {
  const createPermissionAction = (action: PermissionAction): PermissionDecision => {
    if (permission.some(({ node: kindPermission }) => kindPermission[action] === "ALLOW")) {
      return { isAllowed: true };
    }

    const decision = permission[0]?.node?.[action];
    if (!decision || decision === "ALLOW") return getDecision({ action, decision });

    return { isAllowed: false, message: getMessage(action, decision), reason: decision };
  };

  return {
    view: createPermissionAction("view"),
    create: createPermissionAction("create"),
    update: createPermissionAction("update"),
    delete: createPermissionAction("delete"),
  };
}

function getPermissionWithBranchStatus(
  permission: Permission,
  options?: GetPermissionOptions
): Permission {
  const restriction = getMergeRestriction(options?.branch?.status);
  if (restriction || options?.branch?.status === BranchStatus.MERGED) {
    const mergedDenial: PermissionDecision = {
      isAllowed: false,
      message: restriction ?? "Cannot edit objects on a merged branch",
    };
    return {
      view: permission.view,
      create: mergedDenial,
      update: mergedDenial,
      delete: mergedDenial,
    };
  }
  return permission;
}

export function getPermission(
  permission?: Array<{ node: PermissionData }>,
  options?: GetPermissionOptions
): Permission {
  const kindPermission = Array.isArray(permission)
    ? getKindPermission(permission)
    : PERMISSION_ALLOW_ALL;
  const permissionWithNode = options?.node
    ? { ...kindPermission, node: getNodePermission(options.node) }
    : kindPermission;

  return getPermissionWithBranchStatus(permissionWithNode, options);
}
