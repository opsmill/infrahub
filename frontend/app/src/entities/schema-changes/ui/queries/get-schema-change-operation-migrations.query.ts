import { queryOptions, useQuery } from "@tanstack/react-query";

import { keepPreviousDataWithin } from "@/shared/api/keep-previous-data-within";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getSchemaChangeOperationMigrations } from "@/entities/schema-changes/domain/use-cases/get-schema-change-operation-migrations";
import { shouldRetrySchemaChangeRead } from "@/entities/schema-changes/ui/queries/get-schema-change.query";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  SCHEMA_CHANGE_LOOKUP_LIMIT,
  SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export interface SchemaChangeOperationMigrationsQueryParams {
  branchName: string;
  schemaChangeId: string;
  offsetHint: number;
  position: number;
  offset: number;
}

export function getSchemaChangeOperationMigrationsQueryOptions({
  branchName,
  schemaChangeId,
  offsetHint,
  position,
  offset,
}: SchemaChangeOperationMigrationsQueryParams) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.operationMigrations({
      branchName,
      schemaChangeId,
      position,
      limit: SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
      offset,
    }),
    queryFn: () =>
      getSchemaChangeOperationMigrations({
        branchName,
        schemaChangeId,
        offsetHint,
        lookupLimit: SCHEMA_CHANGE_LOOKUP_LIMIT,
        position,
        limit: SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
        offset,
      }),
    placeholderData: keepPreviousDataWithin(
      schemaChangesQueryKeys.schemaChange({ branchName, schemaChangeId })
    ),
    retry: shouldRetrySchemaChangeRead,
  });
}

export function useGetSchemaChangeOperationMigrations(
  params: Omit<SchemaChangeOperationMigrationsQueryParams, "branchName">
) {
  const { currentBranch } = useCurrentBranch();

  return useQuery(
    getSchemaChangeOperationMigrationsQueryOptions({ ...params, branchName: currentBranch.name })
  );
}
