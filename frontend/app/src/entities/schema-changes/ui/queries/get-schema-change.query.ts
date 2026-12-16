import { queryOptions, useQuery } from "@tanstack/react-query";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";

import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import {
  getStagedApplies,
  getStagedState,
  isStagedStateRunning,
} from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { getSchemaChange } from "@/entities/schema-changes/domain/use-cases/get-schema-change";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  SCHEMA_CHANGE_FAILING_NODES_LIMIT,
  SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT,
  SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
  SCHEMA_CHANGE_STEPS_LIMIT,
  SCHEMA_CHANGE_VALIDATIONS_LIMIT,
  STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS,
  STAGED_SCHEMA_CHANGE_STEPS_PAGE_SIZE,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import { useSchemaChangesBranchName } from "@/entities/schema-changes/ui/schema-changes-branch";

export interface SchemaChangeQueryParams {
  branchName: string;
  schemaChangeId: string;
}

/** Whether a staged schema change is being applied or its impact calculated, which ends without a page event. */
export function isStagedSchemaChangeRunning(change: SchemaChangeDetail | undefined): boolean {
  if (change?.status !== SchemaChangeStatus.STAGED) return false;
  return isStagedStateRunning(
    getStagedState({ impact: change.impact, applies: getStagedApplies(change.steps.items) })
  );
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
        stepsPageSize: STAGED_SCHEMA_CHANGE_STEPS_PAGE_SIZE,
        stepMigrationsLimit: SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
        impactMigrationsLimit: SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT,
        validationsLimit: SCHEMA_CHANGE_VALIDATIONS_LIMIT,
        failingNodesLimit: SCHEMA_CHANGE_FAILING_NODES_LIMIT,
      }),
    refetchInterval: ({ state }) =>
      isStagedSchemaChangeRunning(state.data) ? STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS : false,
  });
}

export function useGetSchemaChange(
  params: Omit<SchemaChangeQueryParams, "branchName">,
  { enabled = true }: { enabled?: boolean } = {}
) {
  const branchName = useSchemaChangesBranchName();

  return useQuery({
    ...getSchemaChangeQueryOptions({ ...params, branchName }),
    enabled,
  });
}
