import { queryOptions, useQuery } from "@tanstack/react-query";

import { keepPreviousDataWithin } from "@/shared/api/keep-previous-data-within";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getSchemaChangeOperationMigrations } from "@/entities/schema-changes/domain/use-cases/get-schema-change-operation-migrations";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export interface SchemaChangeOperationMigrationsQueryParams {
  branchName: string;
  schemaChangeId: string;
  position: number;
  offset: number;
}

export function getSchemaChangeOperationMigrationsQueryOptions({
  branchName,
  schemaChangeId,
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
        position,
        limit: SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
        offset,
      }),
    placeholderData: keepPreviousDataWithin(
      schemaChangesQueryKeys.schemaChange({ branchName, schemaChangeId })
    ),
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
