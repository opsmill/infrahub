import { useMutation } from "@tanstack/react-query";

import { queryClient } from "@/shared/api/rest/client";

import {
  type CreateProposedChangeParams,
  createProposedChange,
} from "@/entities/proposed-changes/domain/use-cases/create-proposed-change";
import { proposedChangesQueryKeys } from "@/entities/proposed-changes/ui/queries/proposed-changes.query-keys";

export function useCreateProposedChange(onCreated: () => void) {
  return useMutation({
    mutationFn: (params: CreateProposedChangeParams) => createProposedChange(params),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: proposedChangesQueryKeys.all });
      onCreated();
    },
  });
}
