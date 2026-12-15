import { queryOptions, useQuery } from "@tanstack/react-query";

import { SchemaChangeApplicationStatus } from "@/shared/api/graphql/generated/types";

import { getMergeApplication } from "@/entities/schema-changes/domain/use-cases/get-merge-application";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  MERGE_APPLICATION_POLL_INTERVAL_MS,
  MERGE_APPLICATION_STEPS_LIMIT,
  SCHEMA_CHANGE_FAILING_NODES_LIMIT,
  SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT,
  SCHEMA_CHANGE_VALIDATIONS_LIMIT,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export function getMergeApplicationQueryOptions({ branchName }: { branchName: string }) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.mergeApplication({ branchName }),
    queryFn: () =>
      getMergeApplication({
        sourceBranch: branchName,
        stepsLimit: MERGE_APPLICATION_STEPS_LIMIT,
        migrationsLimit: SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT,
        validationsLimit: SCHEMA_CHANGE_VALIDATIONS_LIMIT,
        failingNodesLimit: SCHEMA_CHANGE_FAILING_NODES_LIMIT,
      }),
    refetchInterval: ({ state }) =>
      state.data?.status === SchemaChangeApplicationStatus.RUNNING
        ? MERGE_APPLICATION_POLL_INTERVAL_MS
        : false,
  });
}

export function useGetMergeApplication(
  { branchName }: { branchName: string },
  { enabled }: { enabled: boolean }
) {
  return useQuery({ ...getMergeApplicationQueryOptions({ branchName }), enabled });
}
