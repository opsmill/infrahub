import { useMutation, useQueryClient } from "@tanstack/react-query";

import type { MutationConfig } from "@/shared/api/types";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  type RunCheckDefinitionParams,
  runCheckDefinition,
} from "@/entities/checks/domain/use-cases/run-check-definition";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";

export const useRunCheckDefinitionMutation = (
  config?: Omit<MutationConfig<typeof runCheckDefinition>, "mutationFn">
) => {
  const queryClient = useQueryClient();
  const { currentBranch } = useCurrentBranch();

  return useMutation({
    mutationFn: (params: Omit<RunCheckDefinitionParams, "branchName">) => {
      return runCheckDefinition({ branchName: currentBranch.name, ...params });
    },
    ...config,
    onSuccess: (...args) => {
      queryClient.invalidateQueries({ queryKey: tasksQueryKeys.all });
      return config?.onSuccess?.(...args);
    },
  });
};
