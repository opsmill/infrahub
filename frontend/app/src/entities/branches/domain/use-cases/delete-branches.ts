import { deleteBranchesFromApi } from "@/entities/branches/api/delete-branches-from-api";
import type { BranchDeletionAnswers } from "@/entities/branches/domain/model/branch-deletion";

export type DeleteBranchesParams = {
  names: string[];
  deleteFromGit?: boolean;
};

export type DeleteBranches = (params: DeleteBranchesParams) => Promise<BranchDeletionAnswers>;

export const deleteBranches: DeleteBranches = async ({ names, deleteFromGit }) => {
  return deleteBranchesFromApi({ names, deleteFromGit });
};
