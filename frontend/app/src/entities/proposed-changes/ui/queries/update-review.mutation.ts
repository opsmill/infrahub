import { useMutation, useQueryClient } from "@tanstack/react-query";

import type { MutationConfig } from "@/shared/api/types";

import {
  type UpdateProposedChangeReviewParams,
  updateProposedChangeReview,
} from "@/entities/proposed-changes/domain/use-cases/update-proposed-change-review";
import { proposedChangesQueryKeys } from "@/entities/proposed-changes/ui/queries/proposed-changes.query-keys";

interface UseUpdateProposedChangeReviewParams
  extends MutationConfig<typeof updateProposedChangeReview> {}

export function useUpdateProposedChangeReview(params: UseUpdateProposedChangeReviewParams) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (params: UpdateProposedChangeReviewParams) => {
      return updateProposedChangeReview(params);
    },
    ...params,
    onSuccess: async (data, variables, onMutateResult, mutationContext) => {
      await queryClient.invalidateQueries({ queryKey: proposedChangesQueryKeys.all });
      await params.onSuccess?.(data, variables, onMutateResult, mutationContext);
    },
  });
}
