import { useQuery } from "@tanstack/react-query";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { getApplyProgress } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { getSchemaChangeStepMigrations } from "@/entities/schema-changes/domain/use-cases/get-schema-change-step-migrations";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  SCHEMA_CHANGE_APPLY_PROGRESS_LIMIT,
  STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

interface StagedApplyProgressParams {
  schemaChangeId: string;
  stepId: string;
  stepOffset: number;
}

/** How many migrations of the running apply ended, read again until the apply ends. */
export function useGetStagedApplyProgress({
  schemaChangeId,
  stepId,
  stepOffset,
}: StagedApplyProgressParams) {
  const { currentBranch } = useCurrentBranch();
  const branchName = currentBranch.name;

  return useQuery({
    queryKey: schemaChangesQueryKeys.applyProgress({ branchName, schemaChangeId, stepId }),
    queryFn: () =>
      getSchemaChangeStepMigrations({
        branchName,
        schemaChangeId,
        stepId,
        stepOffset,
        limit: SCHEMA_CHANGE_APPLY_PROGRESS_LIMIT,
        offset: 0,
      }),
    select: getApplyProgress,
    refetchInterval: STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS,
  });
}
