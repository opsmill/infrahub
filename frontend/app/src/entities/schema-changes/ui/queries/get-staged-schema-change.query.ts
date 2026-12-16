import { queryOptions, useQuery } from "@tanstack/react-query";

import type { StagedSchemaChange } from "@/entities/schema-changes/domain/model/staged-schema-change";
import {
  getStagedState,
  isStagedStateRunning,
} from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { getStagedSchemaChange } from "@/entities/schema-changes/domain/use-cases/get-staged-schema-change";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS,
  STAGED_SCHEMA_CHANGE_STEPS_PAGE_SIZE,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

function isRunning(staged: StagedSchemaChange | null | undefined): boolean {
  return !!staged && isStagedStateRunning(getStagedState(staged));
}

export function getStagedSchemaChangeQueryOptions({ branchName }: { branchName: string }) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.staged({ branchName }),
    queryFn: () =>
      getStagedSchemaChange({ branchName, stepsLimit: STAGED_SCHEMA_CHANGE_STEPS_PAGE_SIZE }),
    refetchInterval: ({ state }) =>
      isRunning(state.data) ? STAGED_SCHEMA_CHANGE_POLL_INTERVAL_MS : false,
  });
}

export function useGetStagedSchemaChange(
  { branchName }: { branchName: string },
  { enabled }: { enabled: boolean }
) {
  return useQuery({ ...getStagedSchemaChangeQueryOptions({ branchName }), enabled });
}
