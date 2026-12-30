import type { PermissionDecision } from "@/entities/permission/domain/model/permission";

export interface CanRunGeneratorsParams {
  isAuthenticated: boolean;
  isDefaultBranch: boolean;
  hasEditDefaultBranch: boolean | undefined;
}

// The backend refuses a run from a signed-out user and, on the default branch, from a user without
// the permission to edit it.
export const canRunGenerators = ({
  isAuthenticated,
  isDefaultBranch,
  hasEditDefaultBranch,
}: CanRunGeneratorsParams): PermissionDecision => {
  if (!isAuthenticated) return { isAllowed: false, message: "Sign in to run generators" };
  if (!isDefaultBranch || hasEditDefaultBranch) return { isAllowed: true };
  if (hasEditDefaultBranch === undefined)
    return { isAllowed: false, message: "Loading permissions..." };

  return {
    isAllowed: false,
    message: "You need permission to edit the default branch to run generators on it",
  };
};
