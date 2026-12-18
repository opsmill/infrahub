import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { getBeforeMergeDataFailingNodes } from "@/entities/schema-changes/domain/use-cases/get-before-merge-data-failing-nodes";
import {
  type BeforeMergeDataFailingNodesKeyParams,
  schemaChangesQueryKeys,
} from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SCHEMA_CHANGE_FAILING_NODES_LIMIT } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export function useGetBeforeMergeDataFailingNodes(
  params: BeforeMergeDataFailingNodesKeyParams,
  { enabled }: { enabled: boolean }
) {
  return useQuery({
    queryKey: schemaChangesQueryKeys.beforeMergeDataFailingNodes(params),
    queryFn: () =>
      getBeforeMergeDataFailingNodes({ ...params, limit: SCHEMA_CHANGE_FAILING_NODES_LIMIT }),
    placeholderData: keepPreviousData,
    enabled,
  });
}
