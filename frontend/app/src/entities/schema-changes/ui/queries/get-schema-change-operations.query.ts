import { queryOptions, useQuery } from "@tanstack/react-query";

import { keepPreviousDataWithin } from "@/shared/api/keep-previous-data-within";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getSchemaChangeOperations } from "@/entities/schema-changes/domain/use-cases/get-schema-change-operations";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  SCHEMA_CHANGE_OPERATION_STATUSES_LIMIT,
  SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export interface SchemaChangeOperationsQueryParams {
  branchName: string;
  schemaChangeId: string;
  offset: number;
}

export function getSchemaChangeOperationsQueryOptions({
  branchName,
  schemaChangeId,
  offset,
}: SchemaChangeOperationsQueryParams) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.operations({
      branchName,
      schemaChangeId,
      limit: SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE,
      offset,
    }),
    queryFn: () =>
      getSchemaChangeOperations({
        branchName,
        schemaChangeId,
        limit: SCHEMA_CHANGE_OPERATIONS_PAGE_SIZE,
        offset,
        migrationStatusesLimit: SCHEMA_CHANGE_OPERATION_STATUSES_LIMIT,
      }),
    placeholderData: keepPreviousDataWithin(
      schemaChangesQueryKeys.schemaChange({ branchName, schemaChangeId })
    ),
  });
}

export function useGetSchemaChangeOperations(
  params: Omit<SchemaChangeOperationsQueryParams, "branchName">
) {
  const { currentBranch } = useCurrentBranch();

  return useQuery(
    getSchemaChangeOperationsQueryOptions({ ...params, branchName: currentBranch.name })
  );
}
