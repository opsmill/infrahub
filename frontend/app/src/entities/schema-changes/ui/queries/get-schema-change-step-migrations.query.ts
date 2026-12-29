import { queryOptions, useQuery } from "@tanstack/react-query";

import { keepPreviousDataWithin } from "@/shared/api/keep-previous-data-within";

import { getSchemaChangeStepMigrations } from "@/entities/schema-changes/domain/use-cases/get-schema-change-step-migrations";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import { useSchemaChangesBranchName } from "@/entities/schema-changes/ui/schema-changes-branch";

export interface SchemaChangeStepMigrationsQueryParams {
  branchName: string;
  schemaChangeId: string;
  stepId: string;
  stepOffset: number;
  offset: number;
}

export function getSchemaChangeStepMigrationsQueryOptions({
  branchName,
  schemaChangeId,
  stepId,
  stepOffset,
  offset,
}: SchemaChangeStepMigrationsQueryParams) {
  return queryOptions({
    // biome-ignore lint/nursery/useTanstackQueryExhaustiveDependencies: the step ID identifies the migrations, and the query fails when the step at this offset is another one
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
        stepId,
        stepOffset,
        limit: SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
        offset,
      }),
    placeholderData: keepPreviousDataWithin(
      schemaChangesQueryKeys.schemaChange({ branchName, schemaChangeId })
    ),
  });
}

export function useGetSchemaChangeStepMigrations(
  params: Omit<SchemaChangeStepMigrationsQueryParams, "branchName">,
  { enabled }: { enabled: boolean }
) {
  const branchName = useSchemaChangesBranchName();

  return useQuery({
    ...getSchemaChangeStepMigrationsQueryOptions({ ...params, branchName }),
    enabled,
  });
}
