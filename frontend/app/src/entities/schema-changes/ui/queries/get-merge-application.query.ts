import { queryOptions, useQuery } from "@tanstack/react-query";

import { SchemaChangeApplicationStatus } from "@/shared/api/graphql/generated/types";
import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import type { MergeApplication } from "@/entities/schema-changes/domain/model/merge-application";
import { getMergeApplication } from "@/entities/schema-changes/domain/use-cases/get-merge-application";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  MERGE_APPLICATION_POLL_INTERVAL_MS,
  MERGE_APPLICATION_STEPS_PAGE_SIZE,
  SCHEMA_CHANGE_FAILING_NODES_LIMIT,
  SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT,
  SCHEMA_CHANGE_VALIDATIONS_LIMIT,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

const PAGE_LIMITS = {
  stepsLimit: MERGE_APPLICATION_STEPS_PAGE_SIZE,
  migrationsLimit: SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT,
  validationsLimit: SCHEMA_CHANGE_VALIDATIONS_LIMIT,
  failingNodesLimit: SCHEMA_CHANGE_FAILING_NODES_LIMIT,
};

function getPollInterval(application: MergeApplication | null | undefined): number | false {
  return application?.status === SchemaChangeApplicationStatus.RUNNING
    ? MERGE_APPLICATION_POLL_INTERVAL_MS
    : false;
}

/** The last merge with all its steps and validation results. */
export function getMergeApplicationQueryOptions({ branchName }: { branchName: string }) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.mergeApplication({ branchName }),
    queryFn: () => getMergeApplication({ sourceBranch: branchName, ...PAGE_LIMITS }),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
    refetchInterval: ({ state }) => getPollInterval(state.data),
  });
}

export function useGetMergeApplication(
  { branchName }: { branchName: string },
  { enabled }: { enabled: boolean }
) {
  return useQuery({ ...getMergeApplicationQueryOptions({ branchName }), enabled });
}
