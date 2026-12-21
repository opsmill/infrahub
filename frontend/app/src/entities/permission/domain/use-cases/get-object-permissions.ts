import type { ContextParams } from "@/shared/api/types";

import { getPermissionsFromApi } from "@/entities/permission/api/get-permissions-from-api";
import type { Permission } from "@/entities/permission/domain/model/permission";
import {
  type GetPermissionOptions,
  getPermission,
} from "@/entities/permission/domain/rules/get-permission";

export interface GetObjectPermissionsArgs
  extends ContextParams,
    Pick<GetPermissionOptions, "branch"> {
  kind: string;
  objectId?: string;
}

export type GetObjectPermissions = (args: GetObjectPermissionsArgs) => Promise<Permission>;

export const getObjectPermissions: GetObjectPermissions = async ({
  branchName,
  atDate,
  branch,
  kind,
  objectId,
}) => {
  const { data } = await getPermissionsFromApi({ kind, objectId, branchName, atDate });

  const permissionData = data[kind]?.permissions?.edges ?? [];
  const nodePermissionData = data[kind]?.edges?.[0]?.node_metadata?.permissions;

  return getPermission(permissionData, { branch, node: nodePermissionData });
};
