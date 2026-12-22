import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { EDIT_DEFAULT_BRANCH } from "@/entities/permission/domain/model/permission";
import { getMergeRestriction } from "@/entities/permission/domain/rules/get-merge-restriction";
import { useHasGlobalPermission } from "@/entities/permission/ui/queries/has-global-permission.query";

export function useObjectWriteRestriction(enabled = true) {
  const { currentBranch, mergeProtection } = useCurrentBranch();
  const mergeRestriction = getMergeRestriction(mergeProtection ?? currentBranch.status);
  const required = enabled && !mergeRestriction && !!currentBranch.is_default;
  const grant = useHasGlobalPermission(EDIT_DEFAULT_BRANCH, { enabled: required });
  if (mergeRestriction) return { isPending: false, reason: mergeRestriction };
  if (!required) return { isPending: false };
  if (grant.isPending)
    return { isPending: true, reason: "Checking permission to edit the default branch..." };
  if (grant.isError)
    return {
      isPending: false,
      reason: "Unable to determine permission to edit the default branch.",
    };
  return {
    isPending: false,
    reason: grant.data
      ? undefined
      : "You don’t have permission to change data on the default branch.",
  };
}
