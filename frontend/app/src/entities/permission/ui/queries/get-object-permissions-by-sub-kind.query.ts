import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import type { ContextParams } from "@/shared/api/types";
import { datetimeAtom } from "@/shared/stores/time.atom";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import type { GetPermissionOptions } from "@/entities/permission/domain/rules/get-permission";
import { getObjectPermissionsBySubKind } from "@/entities/permission/domain/use-cases/get-object-permissions-by-sub-kind";

export interface GetObjectPermissionsBySubKindParams extends ContextParams, GetPermissionOptions {
  kind: string;
  userId?: string;
}

export function getObjectPermissionsBySubKindQueryOptions({
  userId,
  branchName,
  atDate,
  branch,
  kind,
}: GetObjectPermissionsBySubKindParams) {
  const branchStatus = branch?.status;

  return queryOptions({
    queryKey: [branchName, atDate, "permissions-by-sub-kind", kind, userId, branchStatus],
    queryFn: () =>
      getObjectPermissionsBySubKind({
        branchName,
        atDate,
        branch: branchStatus && { status: branchStatus },
        kind,
      }),
  });
}

export function useGetObjectPermissionsBySubKind(kind: string) {
  const auth = useAuth();
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);

  return useQuery(
    getObjectPermissionsBySubKindQueryOptions({
      userId: auth.user?.id,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
      branch: currentBranch,
      kind,
    })
  );
}
