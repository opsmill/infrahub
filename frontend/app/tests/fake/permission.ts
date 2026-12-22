import type { NodePermissionData, Permission } from "@/entities/permission/domain/model/permission";

export type GeneratePermissionOptions = {
  view?: boolean;
  create?: boolean;
  update?: boolean;
  delete?: boolean;
};

export const generatePermission = (options: GeneratePermissionOptions = {}): Permission => {
  const { view = true, create = true, update = true, delete: canDelete = true } = options;

  return {
    view: view ? { isAllowed: true } : { isAllowed: false, message: "View not allowed" },
    create: create ? { isAllowed: true } : { isAllowed: false, message: "Create not allowed" },
    update: update ? { isAllowed: true } : { isAllowed: false, message: "Update not allowed" },
    delete: canDelete ? { isAllowed: true } : { isAllowed: false, message: "Delete not allowed" },
  };
};

export const generateNodePermissionData = (
  overrides: Partial<NodePermissionData> = {}
): NodePermissionData => ({
  update: "ALLOW",
  delete: "ALLOW",
  hand_over: "ALLOW",
  fields: [],
  ...overrides,
});
