import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import type { GetPermissionOptions } from "@/entities/permission/domain/rules/get-permission";
import { getObjectPermissions } from "@/entities/permission/domain/use-cases/get-object-permissions";

export interface GetObjectPermissionsParams
  extends ContextParams,
    Pick<GetPermissionOptions, "branch"> {
  kind: string;
  objectId?: string;
  userId?: string;
}

function getObjectPermissionsQueryKey({
  userId,
  branchName,
  atDate,
  branch,
  kind,
  objectId,
}: GetObjectPermissionsParams) {
  if (!objectId) return [branchName, atDate, "permissions", kind, userId, branch?.status];

  return [
    ...objectQueryKeys.permissions({ objectKind: kind, objectId, branchName, atDate }),
    userId,
    branch?.status,
  ];
}

export const getObjectPermissionsQueryOptions = (params: GetObjectPermissionsParams) => {
  const { branchName, atDate, branch, kind, objectId } = params;

  return queryOptions({
    queryKey: getObjectPermissionsQueryKey(params),
    queryFn: () => {
      return getObjectPermissions({ branchName, atDate, branch, kind, objectId });
    },
  });
};

interface UseGetObjectPermissionsParams {
  objectKind: string;
  objectId?: string;
}

export const useGetObjectPermissions = ({
  objectKind,
  objectId,
}: UseGetObjectPermissionsParams) => {
  const auth = useAuth();
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery(
    getObjectPermissionsQueryOptions({
      userId: auth.user?.id,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
      branch: currentBranch,
      kind: objectKind,
      objectId,
    })
  );
};
