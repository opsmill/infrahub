import {
  GLOBAL_PERMISSION_OBJECT,
  OBJECT_PERMISSION_OBJECT,
} from "@/entities/permission/domain/model/permission";
import {
  ACCOUNT_GENERIC_OBJECT,
  ACCOUNT_GROUP_OBJECT,
  ACCOUNT_ROLE_OBJECT,
} from "@/entities/role-manager/domain/model/account";

export const ROLE_MANAGEMENT_PATH = "/role-management";

export const ROLE_MANAGEMENT_TABS = [
  {
    path: ROLE_MANAGEMENT_PATH,
    icon: "mdi:user-outline",
    label: "Accounts",
    kind: ACCOUNT_GENERIC_OBJECT,
  },
  {
    path: `${ROLE_MANAGEMENT_PATH}/groups`,
    icon: "mdi:user-multiple-outline",
    label: "Groups",
    kind: ACCOUNT_GROUP_OBJECT,
  },
  {
    path: `${ROLE_MANAGEMENT_PATH}/roles`,
    icon: "mdi:user-circle-outline",
    label: "Roles",
    kind: ACCOUNT_ROLE_OBJECT,
  },
  {
    path: `${ROLE_MANAGEMENT_PATH}/global-permissions`,
    icon: "mdi:ticket-confirmation-outline",
    label: "Global Permissions",
    kind: GLOBAL_PERMISSION_OBJECT,
  },
  {
    path: `${ROLE_MANAGEMENT_PATH}/object-permissions`,
    icon: "mdi:ticket-outline",
    label: "Object Permissions",
    kind: OBJECT_PERMISSION_OBJECT,
  },
] as const;
