import { useQuery } from "@tanstack/react-query";
import { useAtomValue } from "jotai";

import { datetimeAtom } from "@/shared/stores/time.atom";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { CHECK_INSTANCE_KIND } from "@/entities/checks/domain/model/check-definition";
import {
  type CheckRunPermission,
  canRunCheckDefinitions,
} from "@/entities/checks/domain/rules/can-run-check-definitions";
import { EDIT_DEFAULT_BRANCH } from "@/entities/permission/domain/model/permission";
import { getPermission } from "@/entities/permission/domain/rules/get-permission";
import { getObjectPermissionsQueryOptions } from "@/entities/permission/ui/queries/get-object-permissions.query";
import { useHasGlobalPermission } from "@/entities/permission/ui/queries/has-global-permission.query";
import { useAllSchemas } from "@/entities/schema/ui/hooks/use-all-schemas";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

// A failed permission request reads as allowed, so the backend decides and its refusal is shown.
export function useCanRunCheckDefinitions(): CheckRunPermission {
  const auth = useAuth();
  const { isAuthenticated } = auth;
  const { currentBranch } = useCurrentBranch();
  const timeMachineDate = useAtomValue(datetimeAtom);
  const isDefaultBranch = !!currentBranch.is_default;
  const isSchemaLoaded = useAllSchemas().length > 0;
  const { schema: checkInstanceSchema } = useSchema(CHECK_INSTANCE_KIND);
  // A branch lacks the kind until it is rebased, and a permission request for a missing kind fails.
  const hasCheckInstanceKind = isSchemaLoaded ? !!checkInstanceSchema : undefined;
  const canRequestPermissions = isAuthenticated && !!hasCheckInstanceKind;
  // Skips the shared write restriction so that the default branch check below gives its own message.
  const permissionQuery = useQuery({
    ...getObjectPermissionsQueryOptions({
      userId: auth.user?.id,
      branchName: currentBranch.name,
      atDate: timeMachineDate,
      branch: currentBranch,
      kind: CHECK_INSTANCE_KIND,
    }),
    enabled: canRequestPermissions,
  });
  const editDefaultBranchQuery = useHasGlobalPermission(EDIT_DEFAULT_BRANCH, {
    enabled: canRequestPermissions && isDefaultBranch,
  });

  const permission =
    permissionQuery.data ??
    (permissionQuery.isError ? getPermission(undefined, { branch: currentBranch }) : undefined);

  return canRunCheckDefinitions({
    isAuthenticated,
    hasCheckInstanceKind,
    create: permission?.create,
    update: permission?.update,
    isDefaultBranch,
    hasEditDefaultBranch:
      editDefaultBranchQuery.data ?? (editDefaultBranchQuery.isError || undefined),
  });
}
