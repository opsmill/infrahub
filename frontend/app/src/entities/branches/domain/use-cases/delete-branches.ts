import { deleteBranchesFromApi } from "@/entities/branches/api/delete-branches-from-api";

export type DeleteBranchesParams = {
  names: string[];
  deleteFromGit?: boolean;
};

export type DeleteBranchesResult = {
  deleted: string[];
  failed: Array<{ name: string; reason: string | null }>;
};

export type DeleteBranches = (params: DeleteBranchesParams) => Promise<DeleteBranchesResult>;

export const deleteBranches: DeleteBranches = async ({ names, deleteFromGit }) => {
  return deleteBranchesFromApi({ names, deleteFromGit });
};
