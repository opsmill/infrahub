import { queryOptions, useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import { getStagedSchemaChange } from "@/entities/schema-changes/domain/use-cases/get-staged-schema-change";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SCHEMA_CHANGE_STEPS_PAGE_SIZE } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

import { getStagedWorkPollInterval } from "./schema-change-poll-interval";

export function getStagedSchemaChangeQueryOptions({ branchName }: { branchName: string }) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.staged({ branchName }),
    queryFn: () => getStagedSchemaChange({ branchName, stepsLimit: SCHEMA_CHANGE_STEPS_PAGE_SIZE }),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
    refetchInterval: ({ state }) => getStagedWorkPollInterval(state.data),
  });
}

export function useGetStagedSchemaChange(
  { branchName }: { branchName: string },
  { enabled }: { enabled: boolean }
) {
  return useQuery({ ...getStagedSchemaChangeQueryOptions({ branchName }), enabled });
}
