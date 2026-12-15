import { queryOptions, useQuery } from "@tanstack/react-query";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";

import { getBeforeMergeResult } from "@/entities/schema-changes/domain/use-cases/get-before-merge-result";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  BEFORE_MERGE_RESULT_POLL_INTERVAL_MS,
  BEFORE_MERGE_STEPS_LIMIT,
  SCHEMA_CHANGE_FAILING_NODES_LIMIT,
  SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT,
  SCHEMA_CHANGE_VALIDATIONS_LIMIT,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export function getBeforeMergeResultQueryOptions({ branchName }: { branchName: string }) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.beforeMerge({ branchName }),
    queryFn: () =>
      getBeforeMergeResult({
        branchName,
        stepsLimit: BEFORE_MERGE_STEPS_LIMIT,
        migrationsLimit: SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT,
        validationsLimit: SCHEMA_CHANGE_VALIDATIONS_LIMIT,
        failingNodesLimit: SCHEMA_CHANGE_FAILING_NODES_LIMIT,
      }),
    refetchInterval: ({ state }) =>
      state.data?.status === SchemaChangeImpactStatus.RUNNING
        ? BEFORE_MERGE_RESULT_POLL_INTERVAL_MS
        : false,
  });
}

export function useGetBeforeMergeResult(
  { branchName }: { branchName: string },
  { enabled }: { enabled: boolean }
) {
  return useQuery({ ...getBeforeMergeResultQueryOptions({ branchName }), enabled });
}
