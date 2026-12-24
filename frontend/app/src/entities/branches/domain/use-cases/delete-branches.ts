import { deleteBranchesFromApi } from "@/entities/branches/api/delete-branches-from-api";
import type { FailedBranchDeletion } from "@/entities/branches/domain/model/branch-deletion";

export type DeleteBranchesParams = {
  names: string[];
  deleteFromGit?: boolean;
};

export type DeleteBranchesResult = {
  deleted: string[];
  failed: FailedBranchDeletion[];
};

export type DeleteBranches = (params: DeleteBranchesParams) => Promise<DeleteBranchesResult>;

export const deleteBranches: DeleteBranches = async ({ names, deleteFromGit }) => {
  return deleteBranchesFromApi({ names, deleteFromGit });
};
