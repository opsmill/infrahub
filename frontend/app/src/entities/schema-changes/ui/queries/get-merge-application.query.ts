import { queryOptions, skipToken, useQuery } from "@tanstack/react-query";

import { SchemaChangeApplicationStatus } from "@/shared/api/graphql/generated/types";

import type { MergeApplication } from "@/entities/schema-changes/domain/model/merge-application";
import { getNextPageOffsets } from "@/entities/schema-changes/domain/rules/pages";
import {
  getMergeApplication,
  getMergeApplicationNextSteps,
} from "@/entities/schema-changes/domain/use-cases/get-merge-application";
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

/** The last merge with the first page of its steps. */
export function getMergeApplicationQueryOptions({ branchName }: { branchName: string }) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.mergeApplication({ branchName }),
    queryFn: () =>
      getMergeApplication({ sourceBranch: branchName, stepsOffset: 0, ...PAGE_LIMITS }),
    refetchInterval: ({ state }) => getPollInterval(state.data),
  });
}

/**
 * The last merge of the branch into the default branch. It renders with the first page of its
 * steps, and the steps of the other pages are added once they are read.
 */
export function useGetMergeApplication(
  { branchName }: { branchName: string },
  { enabled }: { enabled: boolean }
) {
  const query = useQuery({ ...getMergeApplicationQueryOptions({ branchName }), enabled });
  const application = query.data;
  const offsets = application
    ? getNextPageOffsets(
        application.steps.count,
        MERGE_APPLICATION_STEPS_PAGE_SIZE,
        MERGE_APPLICATION_STEPS_PAGE_SIZE
      )
    : [];

  const next = useQuery({
    queryKey: schemaChangesQueryKeys.mergeApplicationNextSteps({
      branchName,
      applicationId: application?.id,
      status: application?.status,
      updatedAt: application?.updated_at,
      offsets,
    }),
    queryFn:
      enabled && application && offsets.length > 0
        ? () =>
            getMergeApplicationNextSteps({
              sourceBranch: branchName,
              applicationId: application.id,
              offsets,
              ...PAGE_LIMITS,
            })
        : skipToken,
    refetchInterval: getPollInterval(application),
  });

  // A page of steps that fails to load fails the whole read, so no step goes missing unseen.
  const error = query.error ?? next.error;
  const refetch = query.error ? query.refetch : next.refetch;
  const nextSteps = next.data;
  if (!application || !nextSteps) return { ...query, error, refetch };
  return {
    ...query,
    error,
    refetch,
    data: {
      ...application,
      steps: { ...application.steps, items: [...application.steps.items, ...nextSteps] },
    } satisfies MergeApplication,
  };
}
