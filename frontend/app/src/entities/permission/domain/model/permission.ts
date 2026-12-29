export const ACCOUNT_PERMISSION_OBJECT = "CoreBasePermission";
export const GLOBAL_PERMISSION_OBJECT = "CoreGlobalPermission";
export const OBJECT_PERMISSION_OBJECT = "CoreObjectPermission";

export const MANAGE_GLOBAL_PREFERENCES = "manage_global_preferences";
export const MANAGE_REPOSITORIES = "manage_repositories";
export const EDIT_DEFAULT_BRANCH = "edit_default_branch";
export const MANAGE_SCHEMA = "manage_schema";
export const REBASE_BRANCH = "rebase_branch";

export const ACTION_ATTRIBUTE = "action";
export const HAND_OVER_ACTION = "hand_over";
export const MANAGE_OWNERSHIP_ACTION = "manage_ownership";

/** Super-admin grant bypasses every other global permission check. */
export const SUPER_ADMIN = "super_admin";

export type PermissionDecisionData = "ALLOW" | "ALLOW_DEFAULT" | "ALLOW_OTHER" | "DENY";

/** Stored decision of a permission object; the account permission report sends it as a string. */
export const PERMISSION_DECISION = {
  DENY: 1,
  ALLOW_DEFAULT: 2,
  ALLOW_OTHER: 4,
  ALLOW_ALL: 6,
} as const;

export const PERMISSION_WILDCARD = "*";

/** A single account-wide permission edge: an action paired with its resolved decision. */
export interface GlobalPermission {
  action: string;
  decision: string;
}

export type PermissionAction = "view" | "create" | "update" | "delete";

export type PermissionData = Record<PermissionAction, PermissionDecisionData> & { kind: string };

export type PermissionDenialReason = Exclude<PermissionDecisionData, "ALLOW">;

export type PermissionDecision =
  | { isAllowed: true; message?: string }
  | { isAllowed: false; message: string; reason?: PermissionDenialReason };

export interface ObjectMetadataPermissions {
  owners: PermissionDecision;
  sources: PermissionDecision;
}

export type NodePermissionAction = Extract<PermissionAction, "update" | "delete">;

export interface FieldPermissionData {
  field: string;
  update: PermissionDecisionData;
}

export interface NodePermissionData extends Record<NodePermissionAction, PermissionDecisionData> {
  hand_over: PermissionDecisionData;
  fields: Array<FieldPermissionData>;
}

export interface NodePermission extends Record<NodePermissionAction, PermissionDecision> {
  handOver: PermissionDecision;
  fields: Record<string, PermissionDecision>;
}

export type Permission = Record<PermissionAction, PermissionDecision> & {
  node?: NodePermission;
};

export const PERMISSION_ALLOW_ALL: Permission = {
  create: { isAllowed: true },
  view: { isAllowed: true },
  update: { isAllowed: true },
  delete: { isAllowed: true },
};

export const PERMISSION_DENY_ALL: Permission = {
  create: { isAllowed: false, message: "Loading permissions..." },
  view: { isAllowed: false, message: "Loading permissions..." },
  update: { isAllowed: false, message: "Loading permissions..." },
  delete: { isAllowed: false, message: "Loading permissions..." },
};
