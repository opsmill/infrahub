import { keepPreviousData, useQuery } from "@tanstack/react-query";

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
  return useQuery({
    queryKey: schemaChangesQueryKeys.beforeMergeFailingNodes(params),
    queryFn: () =>
      getBeforeMergeFailingNodes({ ...params, limit: SCHEMA_CHANGE_FAILING_NODES_LIMIT }),
    placeholderData: keepPreviousData,
    enabled,
  });
}
