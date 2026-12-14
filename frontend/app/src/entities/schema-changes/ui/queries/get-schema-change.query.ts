import { queryOptions, useQuery } from "@tanstack/react-query";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { SchemaChangeNotFoundError } from "@/entities/schema-changes/domain/model/schema-change-not-found-error";
import { getSchemaChange } from "@/entities/schema-changes/domain/use-cases/get-schema-change";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  SCHEMA_CHANGE_FAILING_NODES_LIMIT,
  SCHEMA_CHANGE_LOOKUP_LIMIT,
  SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
  SCHEMA_CHANGE_READ_MAX_RETRIES,
  SCHEMA_CHANGE_STEPS_LIMIT,
  SCHEMA_CHANGE_VALIDATIONS_LIMIT,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export interface SchemaChangeQueryParams {
  branchName: string;
  schemaChangeId: string;
  offsetHint: number;
}

export function shouldRetrySchemaChangeRead(failureCount: number, error: Error) {
  return (
    !(error instanceof SchemaChangeNotFoundError) && failureCount < SCHEMA_CHANGE_READ_MAX_RETRIES
  );
}

export function getSchemaChangeQueryOptions({
  branchName,
  schemaChangeId,
  offsetHint,
}: SchemaChangeQueryParams) {
  return queryOptions({
    // The offset only speeds up the read; the answer depends on the branch and the ID alone.
    queryKey: schemaChangesQueryKeys.detail({ branchName, schemaChangeId }),
    queryFn: () =>
      getSchemaChange({
        branchName,
        schemaChangeId,
        offsetHint,
        lookupLimit: SCHEMA_CHANGE_LOOKUP_LIMIT,
        stepsLimit: SCHEMA_CHANGE_STEPS_LIMIT,
        stepMigrationsLimit: SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
        validationsLimit: SCHEMA_CHANGE_VALIDATIONS_LIMIT,
        failingNodesLimit: SCHEMA_CHANGE_FAILING_NODES_LIMIT,
      }),
    retry: shouldRetrySchemaChangeRead,
  });
}

export function useGetSchemaChange(params: Omit<SchemaChangeQueryParams, "branchName">) {
  const { currentBranch } = useCurrentBranch();

  return useQuery(getSchemaChangeQueryOptions({ ...params, branchName: currentBranch.name }));
}
