import { queryOptions, useQuery } from "@tanstack/react-query";

import { keepPreviousDataWithin } from "@/shared/api/keep-previous-data-within";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getSchemaChangeStepMigrations } from "@/entities/schema-changes/domain/use-cases/get-schema-change-step-migrations";
import { shouldRetrySchemaChangeRead } from "@/entities/schema-changes/ui/queries/get-schema-change.query";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  SCHEMA_CHANGE_LOOKUP_LIMIT,
  SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export interface SchemaChangeStepMigrationsQueryParams {
  branchName: string;
  schemaChangeId: string;
  offsetHint: number;
  stepId: string;
  stepOffset: number;
  offset: number;
}

export function getSchemaChangeStepMigrationsQueryOptions({
  branchName,
  schemaChangeId,
  offsetHint,
  stepId,
  stepOffset,
  offset,
}: SchemaChangeStepMigrationsQueryParams) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.stepMigrations({
      branchName,
      schemaChangeId,
      stepId,
      limit: SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
      offset,
    }),
    queryFn: () =>
      getSchemaChangeStepMigrations({
        branchName,
        schemaChangeId,
        offsetHint,
        lookupLimit: SCHEMA_CHANGE_LOOKUP_LIMIT,
        stepId,
        stepOffset,
        limit: SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
        offset,
      }),
    placeholderData: keepPreviousDataWithin(
      schemaChangesQueryKeys.schemaChange({ branchName, schemaChangeId })
    ),
    retry: shouldRetrySchemaChangeRead,
  });
}

export function useGetSchemaChangeStepMigrations(
  params: Omit<SchemaChangeStepMigrationsQueryParams, "branchName">,
  { enabled }: { enabled: boolean }
) {
  const { currentBranch } = useCurrentBranch();

  return useQuery({
    ...getSchemaChangeStepMigrationsQueryOptions({ ...params, branchName: currentBranch.name }),
    enabled,
  });
}
