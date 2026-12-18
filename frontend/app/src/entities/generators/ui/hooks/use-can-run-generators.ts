import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { canRunGenerators } from "@/entities/generators/domain/rules/can-run-generators";
import { EDIT_DEFAULT_BRANCH } from "@/entities/permission/domain/model/permission";
import { useHasGlobalPermission } from "@/entities/permission/ui/queries/has-global-permission.query";

// A failed permission request reads as allowed, so the backend decides and its refusal is shown.
export function useCanRunGenerators() {
  const { isAuthenticated } = useAuth();
  const { currentBranch } = useCurrentBranch();
  const isDefaultBranch = !!currentBranch.is_default;
  const editDefaultBranchQuery = useHasGlobalPermission(EDIT_DEFAULT_BRANCH, {
    enabled: isAuthenticated && isDefaultBranch,
  });

  return canRunGenerators({
    isAuthenticated,
    isDefaultBranch,
    hasEditDefaultBranch:
      editDefaultBranchQuery.data ?? (editDefaultBranchQuery.isError || undefined),
  });
}
