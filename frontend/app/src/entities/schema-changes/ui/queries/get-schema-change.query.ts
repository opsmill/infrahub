import { queryOptions, useQuery } from "@tanstack/react-query";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import { getStagedApplies } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { getSchemaChange } from "@/entities/schema-changes/domain/use-cases/get-schema-change";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  SCHEMA_CHANGE_APPLY_PROGRESS_LIMIT,
  SCHEMA_CHANGE_FAILING_NODES_LIMIT,
  SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT,
  SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
  SCHEMA_CHANGE_STEPS_LIMIT,
  SCHEMA_CHANGE_STEPS_PAGE_SIZE,
  SCHEMA_CHANGE_VALIDATIONS_LIMIT,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import { useSchemaChangesBranchName } from "@/entities/schema-changes/ui/schema-changes-branch";

import {
  getSchemaChangePollInterval,
  getStagedWorkPollInterval,
} from "./schema-change-poll-interval";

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
        stepsPageSize: SCHEMA_CHANGE_STEPS_PAGE_SIZE,
        stepMigrationsLimit: SCHEMA_CHANGE_MIGRATIONS_PAGE_SIZE,
        failedApplyMigrationsLimit: SCHEMA_CHANGE_APPLY_PROGRESS_LIMIT,
        impactMigrationsLimit: SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT,
        validationsLimit: SCHEMA_CHANGE_VALIDATIONS_LIMIT,
        failingNodesLimit: SCHEMA_CHANGE_FAILING_NODES_LIMIT,
      }),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
    refetchInterval: ({ state }) =>
      state.data?.status === SchemaChangeStatus.RUNNING
        ? getSchemaChangePollInterval(state.data.created_at)
        : state.data?.status === SchemaChangeStatus.STAGED
          ? getStagedWorkPollInterval({
              impact: state.data.impact,
              applies: getStagedApplies(state.data.steps.items),
            })
          : false,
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
