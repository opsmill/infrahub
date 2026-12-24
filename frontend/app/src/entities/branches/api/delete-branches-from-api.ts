import { deleteBranchFromApi } from "@/entities/branches/api/delete-branch-from-api";
import type { FailedBranchDeletion } from "@/entities/branches/domain/model/branch-deletion";

export type DeleteBranchesFromApiParams = {
  names: string[];
  deleteFromGit?: boolean;
};

export type DeleteBranchesFromApiResult = {
  deleted: string[];
  failed: FailedBranchDeletion[];
};

export async function deleteBranchesFromApi(
  params: DeleteBranchesFromApiParams
): Promise<DeleteBranchesFromApiResult> {
  const results = await Promise.allSettled(
    params.names.map((name) => deleteBranchFromApi({ name, deleteFromGit: params.deleteFromGit }))
  );

  return params.names.reduce<DeleteBranchesFromApiResult>(
    (acc, name, index) => {
      const result = results[index];
      const isSuccess = result?.status === "fulfilled" && result.value.data?.BranchDelete?.ok;
      if (isSuccess) return { ...acc, deleted: [...acc.deleted, name] };

      const reason =
        result?.status === "rejected" && result.reason instanceof Error
          ? result.reason.message
          : null;
      return { ...acc, failed: [...acc.failed, { name, reason }] };
    },
    { deleted: [], failed: [] }
  );
}
