import {
  type SyncRepositoryFromApiParams,
  syncRepositoryFromApi,
} from "@/entities/repository/api/sync-repository-from-api";

export type SyncRepositoryParams = SyncRepositoryFromApiParams;

export interface SyncRepositoryResult {
  ok: boolean;
  taskId?: string;
}

export type SyncRepository = (params: SyncRepositoryParams) => Promise<SyncRepositoryResult>;

export const syncRepository: SyncRepository = async (params) => {
  const { data, errors } = await syncRepositoryFromApi(params);

  if (errors?.[0]?.message) {
    throw new Error(errors[0].message);
  }

  if (!data?.InfrahubRepositorySync) {
    throw new Error("Failed to start the sync of the repository");
  }

  const result = data.InfrahubRepositorySync;

  return {
    ok: result.ok ?? false,
    taskId: result.task?.id ?? undefined,
  };
};
