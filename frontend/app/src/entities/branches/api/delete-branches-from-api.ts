import { deleteBranchFromApi } from "@/entities/branches/api/delete-branch-from-api";
import type {
  BranchDeletionAnswers,
  BranchToDelete,
} from "@/entities/branches/domain/model/branch-deletion";

export type DeleteBranchesFromApiParams = {
  branches: BranchToDelete[];
  deleteFromGit?: boolean;
};

export async function deleteBranchesFromApi(
  params: DeleteBranchesFromApiParams
): Promise<BranchDeletionAnswers> {
  const results = await Promise.allSettled(
    params.branches.map(({ name }) =>
      deleteBranchFromApi({ name, deleteFromGit: params.deleteFromGit })
    )
  );

  return params.branches.reduce<BranchDeletionAnswers>(
    (answers, { id, name }, index) => {
      const result = results[index];
      const deletion = result?.status === "fulfilled" ? result.value.data?.BranchDelete : null;
      if (deletion?.ok) {
        const taskId = deletion.task?.id ?? null;
        return { ...answers, accepted: [...answers.accepted, { id, name, taskId }] };
      }

      const reason =
        result?.status === "rejected" && result.reason instanceof Error
          ? result.reason.message
          : null;
      return { ...answers, refused: [...answers.refused, { name, reason }] };
    },
    { accepted: [], refused: [] }
  );
}
