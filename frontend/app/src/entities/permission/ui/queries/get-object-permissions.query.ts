import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { BranchStatus } from "@/shared/api/graphql/generated/types";
import type { ContextParams } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import type { GetPermissionOptions } from "@/entities/permission/domain/rules/get-permission";
import { getObjectPermissions } from "@/entities/permission/domain/use-cases/get-object-permissions";
import { useObjectWriteRestriction } from "@/entities/permission/ui/use-object-write-restriction";

export interface GetObjectPermissionsParams
  extends ContextParams,
    Pick<GetPermissionOptions, "branch"> {
  kind: string;
  objectId?: string;
  userId?: string;
}

interface ObjectPermissionsKeyParams extends Omit<GetObjectPermissionsParams, "branch"> {
  branchStatus?: BranchStatus;
}

function getObjectPermissionsQueryKey({
  userId,
  branchName,
  atDate,
  branchStatus,
  kind,
  objectId,
}: ObjectPermissionsKeyParams) {
  if (!objectId) return [branchName, atDate, "permissions", kind, userId, branchStatus];

  return [
    ...objectQueryKeys.permissions({ objectKind: kind, objectId, branchName, atDate }),
    userId,
    branchStatus,
  ];
}

export const getObjectPermissionsQueryOptions = ({
  userId,
  branchName,
  atDate,
  branch,
  kind,
  objectId,
}: GetObjectPermissionsParams) => {
  const branchStatus = branch?.status;

  return queryOptions({
    queryKey: getObjectPermissionsQueryKey({
      userId,
      branchName,
      atDate,
      branchStatus,
      kind,
      objectId,
    }),
    queryFn: () => {
      return getObjectPermissions({
        branchName,
        atDate,
        branch: branchStatus && { status: branchStatus },
        kind,
        objectId,
      });
    },
  });
};

interface UseGetObjectPermissionsParams {
  objectKind: string;
  enabled?: boolean;
  objectId?: string;
}

export const useGetObjectPermissions = ({
  objectKind,
  objectId,
  enabled = true,
}: UseGetObjectPermissionsParams) => {
  const auth = useAuth();
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  const { reason: restriction, isPending } = useObjectWriteRestriction(enabled);
  const query = useQuery({
    enabled,
    select: (permission) => {
      if (!restriction) return permission;
      const denied = { isAllowed: false, message: restriction } as const;
      return {
        view: permission.view,
        create: permission.create.isAllowed ? denied : permission.create,
        update: permission.update.isAllowed ? denied : permission.update,
        delete: permission.delete.isAllowed ? denied : permission.delete,
      };
    },
    ...getObjectPermissionsQueryOptions({
      userId: auth.user?.id,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
      branch: currentBranch,
      kind: objectKind,
      objectId,
    }),
  });
  return isPending ? { ...query, isPending: true as const } : query;
};
