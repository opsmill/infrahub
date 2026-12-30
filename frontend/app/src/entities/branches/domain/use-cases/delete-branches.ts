import { deleteBranchesFromApi } from "@/entities/branches/api/delete-branches-from-api";
import type {
  BranchDeletionAnswers,
  BranchToDelete,
} from "@/entities/branches/domain/model/branch-deletion";

export type DeleteBranchesParams = {
  branches: BranchToDelete[];
  deleteFromGit?: boolean;
};

export type DeleteBranches = (params: DeleteBranchesParams) => Promise<BranchDeletionAnswers>;

export const deleteBranches: DeleteBranches = async ({ branches, deleteFromGit }) => {
  return deleteBranchesFromApi({ branches, deleteFromGit });
};
