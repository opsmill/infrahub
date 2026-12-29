import { useQuery } from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import { getStagedApplyProgress } from "@/entities/schema-changes/domain/use-cases/get-staged-apply-progress";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import { SCHEMA_CHANGE_APPLY_PROGRESS_LIMIT } from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import { useSchemaChangesBranchName } from "@/entities/schema-changes/ui/schema-changes-branch";

import { getSchemaChangePollInterval } from "./schema-change-poll-interval";

interface StagedApplyProgressParams {
  schemaChangeId: string;
  stepId: string;
  stepOffset: number;
  updatedAt: string;
}

/** How many migrations of the running apply ended, read again until the apply ends. */
export function useGetStagedApplyProgress({
  schemaChangeId,
  stepId,
  stepOffset,
  updatedAt,
}: StagedApplyProgressParams) {
  const branchName = useSchemaChangesBranchName();

  return useQuery({
    // biome-ignore lint/nursery/useTanstackQueryExhaustiveDependencies: the step ID identifies the migrations, and the query fails when the step at this offset is another one
    queryKey: schemaChangesQueryKeys.applyProgress({ branchName, schemaChangeId, stepId }),
    queryFn: () =>
      getStagedApplyProgress({
        branchName,
        schemaChangeId,
        stepId,
        stepOffset,
        limit: SCHEMA_CHANGE_APPLY_PROGRESS_LIMIT,
      }),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
    refetchInterval: () => getSchemaChangePollInterval(updatedAt),
  });
}
