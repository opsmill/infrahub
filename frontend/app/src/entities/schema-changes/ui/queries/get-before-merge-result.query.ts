import { queryOptions, skipToken, useQuery } from "@tanstack/react-query";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import { getNextPageOffsets } from "@/entities/schema-changes/domain/rules/pages";
import {
  getBeforeMergeNextSteps,
  getBeforeMergeResult,
} from "@/entities/schema-changes/domain/use-cases/get-before-merge-result";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  BEFORE_MERGE_RESULT_POLL_INTERVAL_MS,
  BEFORE_MERGE_STEPS_PAGE_SIZE,
  SCHEMA_CHANGE_FAILING_NODES_LIMIT,
  SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT,
  SCHEMA_CHANGE_VALIDATIONS_LIMIT,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

const PAGE_LIMITS = {
  stepsLimit: BEFORE_MERGE_STEPS_PAGE_SIZE,
  migrationsLimit: SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT,
  validationsLimit: SCHEMA_CHANGE_VALIDATIONS_LIMIT,
  failingNodesLimit: SCHEMA_CHANGE_FAILING_NODES_LIMIT,
};

function getPollInterval(result: BeforeMergeResult | null | undefined): number | false {
  return result?.status === SchemaChangeImpactStatus.RUNNING
    ? BEFORE_MERGE_RESULT_POLL_INTERVAL_MS
    : false;
}

/** The result with the first page of its steps. */
export function getBeforeMergeResultQueryOptions({ branchName }: { branchName: string }) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.beforeMerge({ branchName }),
    queryFn: () => getBeforeMergeResult({ branchName, stepsOffset: 0, ...PAGE_LIMITS }),
    refetchInterval: ({ state }) => getPollInterval(state.data),
  });
}

/**
 * The result of the check of a merge. It renders with the first page of its steps, and the steps
 * of the other pages are added once they are read.
 */
export function useGetBeforeMergeResult(
  { branchName }: { branchName: string },
  { enabled }: { enabled: boolean }
) {
  const query = useQuery({ ...getBeforeMergeResultQueryOptions({ branchName }), enabled });
  const result = query.data;
  const offsets = result
    ? getNextPageOffsets(
        result.steps.count,
        BEFORE_MERGE_STEPS_PAGE_SIZE,
        BEFORE_MERGE_STEPS_PAGE_SIZE
      )
    : [];

  const next = useQuery({
    queryKey: schemaChangesQueryKeys.beforeMergeNextSteps({
      branchName,
      resultId: result?.id,
      status: result?.status,
      calculatedAt: result?.calculated_at,
      offsets,
    }),
    queryFn:
      enabled && result && offsets.length > 0
        ? () =>
            getBeforeMergeNextSteps({ branchName, resultId: result.id, offsets, ...PAGE_LIMITS })
        : skipToken,
    refetchInterval: getPollInterval(result),
  });

  // A page of steps that fails to load fails the whole read, so no step goes missing unseen.
  const error = query.error ?? next.error;
  const refetch = query.error ? query.refetch : next.refetch;
  const nextSteps = next.data;
  if (!result || !nextSteps) return { ...query, error, refetch };
  return {
    ...query,
    error,
    refetch,
    data: {
      ...result,
      steps: { ...result.steps, items: [...result.steps.items, ...nextSteps] },
    } satisfies BeforeMergeResult,
  };
}
