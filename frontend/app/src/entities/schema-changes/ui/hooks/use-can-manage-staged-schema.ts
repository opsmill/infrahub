import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { EDIT_DEFAULT_BRANCH, MANAGE_SCHEMA } from "@/entities/permission/domain/model/permission";
import { useHasGlobalPermission } from "@/entities/permission/ui/queries/has-global-permission.query";

interface StagedSchemaPermission {
  canManage: boolean;
  /** Why the user cannot apply, recalculate or discard the staged schema of the branch, or null when they can. */
  denial: string | null;
}

/** Whether the user can act on the staged schema of a branch: the default branch also asks for the right to edit it. */
export function useCanManageStagedSchema(branchName: string): StagedSchemaPermission {
  const defaultBranch = useDefaultBranch();
  const isDefaultBranch = branchName === defaultBranch?.name;
  const { data: canManageSchema = false } = useHasGlobalPermission(MANAGE_SCHEMA);
  const { data: canEditDefaultBranch = false } = useHasGlobalPermission(EDIT_DEFAULT_BRANCH, {
    enabled: isDefaultBranch,
  });

  if (!canManageSchema) {
    return {
      canManage: false,
      denial: "Ask an administrator for the permission to manage the schema.",
    };
  }
  if (isDefaultBranch && !canEditDefaultBranch) {
    return {
      canManage: false,
      denial: "Ask an administrator for the permission to edit the default branch.",
    };
  }
  return { canManage: true, denial: null };
}
