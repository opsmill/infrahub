import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams, QueryConfig } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import type { GetPermissionOptions } from "@/entities/permission/domain/rules/get-permission";
import { getObjectPermissions } from "@/entities/permission/domain/use-cases/get-object-permissions";

export interface GetObjectPermissionsParams extends ContextParams, GetPermissionOptions {
  kind: string;
  userId?: string;
}

export const getObjectPermissionsQueryOptions = ({
  userId,
  branchName,
  atDate,
  branch,
  kind,
}: GetObjectPermissionsParams) => {
  return queryOptions({
    queryKey: [branchName, atDate, "permissions", kind, userId, branch?.status],
    queryFn: () => {
      return getObjectPermissions({ branchName, atDate, branch, kind });
    },
  });
};

export const useGetObjectPermissions = (
  kind: string,
  config?: QueryConfig<typeof getObjectPermissionsQueryOptions>
) => {
  const auth = useAuth();
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery({
    ...getObjectPermissionsQueryOptions({
      userId: auth.user?.id,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
      branch: currentBranch,
      kind,
    }),
    ...config,
  });
};
