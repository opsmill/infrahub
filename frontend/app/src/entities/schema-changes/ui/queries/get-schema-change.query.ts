import { queryOptions, useQuery } from "@tanstack/react-query";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getSchemaChange } from "@/entities/schema-changes/domain/use-cases/get-schema-change";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  SCHEMA_CHANGE_FAILING_NODES_LIMIT,
  SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
  SCHEMA_CHANGE_STEPS_LIMIT,
  SCHEMA_CHANGE_VALIDATIONS_LIMIT,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export interface SchemaChangeQueryParams {
  branchName: string;
  schemaChangeId: string;
}

export function getSchemaChangeQueryOptions({
  branchName,
  schemaChangeId,
}: SchemaChangeQueryParams) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.detail({ branchName, schemaChangeId }),
    queryFn: () =>
      getSchemaChange({
        branchName,
        schemaChangeId,
        stepsLimit: SCHEMA_CHANGE_STEPS_LIMIT,
        stepMigrationsLimit: SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
        validationsLimit: SCHEMA_CHANGE_VALIDATIONS_LIMIT,
        failingNodesLimit: SCHEMA_CHANGE_FAILING_NODES_LIMIT,
      }),
  });
}

export function useGetSchemaChange(
  params: Omit<SchemaChangeQueryParams, "branchName">,
  { enabled = true }: { enabled?: boolean } = {}
) {
  const { currentBranch } = useCurrentBranch();

  return useQuery({
    ...getSchemaChangeQueryOptions({ ...params, branchName: currentBranch.name }),
    enabled,
  });
}
