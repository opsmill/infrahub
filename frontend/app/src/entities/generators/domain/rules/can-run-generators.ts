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
}: CanRunGeneratorsParams): boolean => {
  return isAuthenticated && (!isDefaultBranch || hasEditDefaultBranch === true);
};
