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
  return useQuery({
    queryKey: [...schemaChangesQueryKeys.beforeMergeFailingNodes(validation), offset],
    queryFn: () =>
      getBeforeMergeFailingNodes({
        ...validation,
        offset,
        limit: SCHEMA_CHANGE_FAILING_NODES_LIMIT,
      }),
    placeholderData: keepPreviousDataWithin(
      schemaChangesQueryKeys.beforeMergeFailingNodes(validation)
    ),
    enabled,
  });
}
