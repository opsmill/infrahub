import { BranchStatus } from "@/shared/api/graphql/generated/types";

import { useBranchStatus } from "@/entities/branches/ui/hooks/use-branch-status";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { EDIT_DEFAULT_BRANCH, MANAGE_SCHEMA } from "@/entities/permission/domain/model/permission";
import { useHasGlobalPermission } from "@/entities/permission/ui/queries/has-global-permission.query";

interface StagedSchemaPermission {
  canManage: boolean;
  writeDenial?: string;
  /** Why the user cannot apply, recalculate or discard the staged schema of the branch, or null when they can. */
  denial: string | null;
}

const CHECKING_PERMISSIONS = "Checking your permissions…";

/**
 * Whether the user can act on the staged schema of a branch: the default branch also asks for the
 * right to edit it, and a merged branch keeps its staged schema as it is.
 */
export function useCanManageStagedSchema(branchName: string): StagedSchemaPermission {
  const defaultBranch = useDefaultBranch();
  const branchStatus = useBranchStatus(branchName);
  const isDefaultBranch = branchName === defaultBranch?.name;
  const manageSchema = useHasGlobalPermission(MANAGE_SCHEMA);
  const editDefaultBranch = useHasGlobalPermission(EDIT_DEFAULT_BRANCH, {
    enabled: isDefaultBranch,
  });
  const permissions = isDefaultBranch ? [manageSchema, editDefaultBranch] : [manageSchema];

  const failed = permissions.find(({ error }) => error);
  if (failed?.error) {
    return {
      canManage: false,
      denial: `Could not check your permissions: ${failed.error.message}`,
    };
  }
  if (!defaultBranch || permissions.some(({ isPending }) => isPending)) {
    return { canManage: false, denial: CHECKING_PERMISSIONS };
  }
  if (!manageSchema.data) {
    return {
      canManage: false,
      denial: "Ask an administrator for the permission to manage the schema.",
    };
  }
  if (isDefaultBranch && !editDefaultBranch.data) {
    return {
      canManage: false,
      denial: "Ask an administrator for the permission to edit the default branch.",
    };
  }
  if (branchStatus === BranchStatus.MERGED) {
    return {
      canManage: false,
      denial: `${branchName} has already merged. You can no longer apply or discard its staged schema or recalculate the impact.`,
    };
  }
  if (branchStatus === BranchStatus.NEED_REBASE) {
    return { canManage: true, denial: null, writeDenial: "Rebase the branch first." };
  }
  if (branchStatus === BranchStatus.MERGING || branchStatus === BranchStatus.MERGE_FAILED) {
    return {
      canManage: true,
      denial: null,
      writeDenial:
        branchStatus === BranchStatus.MERGING
          ? "Wait for the merge to finish."
          : "Resolve the failed merge first.",
    };
  }
  return { canManage: true, denial: null };
}
