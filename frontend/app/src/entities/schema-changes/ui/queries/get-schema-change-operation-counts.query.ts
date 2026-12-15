import { queryOptions, useQuery } from "@tanstack/react-query";

import { getSchemaChangeOperationCounts } from "@/entities/schema-changes/domain/use-cases/get-schema-change-operation-counts";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";

interface SchemaChangeOperationCountsQueryParams {
  branchName: string;
  schemaChangeIds: string[];
}

export function getSchemaChangeOperationCountsQueryOptions({
  branchName,
  schemaChangeIds,
}: SchemaChangeOperationCountsQueryParams) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.operationCounts({ branchName, schemaChangeIds }),
    queryFn: () => getSchemaChangeOperationCounts({ branchName, schemaChangeIds }),
  });
}

export function useGetSchemaChangeOperationCounts(params: SchemaChangeOperationCountsQueryParams) {
  return useQuery({
    ...getSchemaChangeOperationCountsQueryOptions(params),
    enabled: params.schemaChangeIds.length > 0,
  });
}
