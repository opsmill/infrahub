import { useQuery } from "@tanstack/react-query";

import { keepPreviousDataWithin } from "@/shared/api/keep-previous-data-within";

import { getBeforeMergeFailingNodes } from "@/entities/schema-changes/domain/use-cases/get-before-merge-failing-nodes";
import {
  type BeforeMergeFailingNodesKeyParams,
  schemaChangesQueryKeys,
} from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SCHEMA_CHANGE_FAILING_NODES_LIMIT } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export function useGetBeforeMergeFailingNodes(
  params: BeforeMergeFailingNodesKeyParams,
  { enabled }: { enabled: boolean }
) {
  const { offset, ...validation } = params;
  const validationKey = schemaChangesQueryKeys.beforeMergeFailingNodes(validation);
  return useQuery({
    queryKey: [...validationKey, offset],
    queryFn: () =>
      getBeforeMergeFailingNodes({ ...params, limit: SCHEMA_CHANGE_FAILING_NODES_LIMIT }),
    placeholderData: keepPreviousDataWithin(validationKey),
    enabled,
  });
}
