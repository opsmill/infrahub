import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { CHECK_INSTANCE_KIND } from "@/entities/checks/domain/model/check-definition";
import {
  type CheckRunPermission,
  canRunCheckDefinitions,
} from "@/entities/checks/domain/rules/can-run-check-definitions";
import { EDIT_DEFAULT_BRANCH } from "@/entities/permission/domain/model/permission";
import { useGetObjectPermissions } from "@/entities/permission/ui/queries/get-object-permissions.query";
import { useHasGlobalPermission } from "@/entities/permission/ui/queries/has-global-permission.query";

export function useCanRunCheckDefinitions(): CheckRunPermission {
  const { isAuthenticated } = useAuth();
  const { currentBranch } = useCurrentBranch();
  const isDefaultBranch = !!currentBranch.is_default;
  const { data: permission } = useGetObjectPermissions(CHECK_INSTANCE_KIND);
  const { data: hasEditDefaultBranch } = useHasGlobalPermission(EDIT_DEFAULT_BRANCH, {
    enabled: isAuthenticated && isDefaultBranch,
  });

  return canRunCheckDefinitions({
    isAuthenticated,
    create: permission?.create,
    update: permission?.update,
    isDefaultBranch,
    hasEditDefaultBranch,
  });
}
