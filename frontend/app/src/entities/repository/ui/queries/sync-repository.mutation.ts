import { useMutation, useQueryClient } from "@tanstack/react-query";

import type { BranchContextParams, MutationConfig } from "@/shared/api/types";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type SyncRepositoryParams,
  syncRepository,
} from "@/entities/repository/domain/use-cases/sync-repository";
import { repositoriesQueryKeys } from "@/entities/repository/ui/queries/repository.query-keys";

interface SyncRepositoryProps extends MutationConfig<typeof syncRepository> {}

export const SYNC_REPOSITORY_MUTATION_KEY = ["repository", "sync"] as const;

export function useSyncRepositoryMutation(config?: Omit<SyncRepositoryProps, "mutationFn">) {
  const { currentBranch } = useCurrentBranch();
  const queryClient = useQueryClient();

  return useMutation({
    mutationKey: SYNC_REPOSITORY_MUTATION_KEY,
    mutationFn: (params: Omit<SyncRepositoryParams, keyof BranchContextParams>) => {
      return syncRepository({ branchName: currentBranch.name, ...params });
    },
    ...config,
    // The card shows the started run at once instead of at its next idle check.
    onSuccess: (...args) => {
      queryClient.invalidateQueries({
        queryKey: repositoriesQueryKeys.activity({ repositoryId: args[1].repositoryId }),
      });
      return config?.onSuccess?.(...args);
    },
  });
}
