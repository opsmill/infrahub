import { queryOptions, skipToken, useQuery } from "@tanstack/react-query";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import { getNextPageOffsets } from "@/entities/schema-changes/domain/rules/pages";
import {
  getBeforeMergeNextDataValidations,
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
  dataValidationsLimit: SCHEMA_CHANGE_VALIDATIONS_LIMIT,
  failingNodesLimit: SCHEMA_CHANGE_FAILING_NODES_LIMIT,
};

function getPollInterval(result: BeforeMergeResult | null | undefined): number | false {
  return result?.status === SchemaChangeImpactStatus.RUNNING
    ? BEFORE_MERGE_RESULT_POLL_INTERVAL_MS
    : false;
}

/** The result with the first page of its steps and of its data validations. */
export function getBeforeMergeResultQueryOptions({ branchName }: { branchName: string }) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.beforeMerge({ branchName }),
    queryFn: () => getBeforeMergeResult({ branchName, stepsOffset: 0, ...PAGE_LIMITS }),
    refetchInterval: ({ state }) => getPollInterval(state.data),
  });
}

/**
 * The result of the check of a merge. It renders with the first page of its steps and of its data
 * validations, and the items of the other pages are added once they are read.
 */
export function useGetBeforeMergeResult(
  { branchName }: { branchName: string },
  { enabled }: { enabled: boolean }
) {
  const query = useQuery({ ...getBeforeMergeResultQueryOptions({ branchName }), enabled });
  const result = query.data;
  const resultKey = {
    branchName,
    resultId: result?.id,
    status: result?.status,
    calculatedAt: result?.calculated_at,
  };
  const stepOffsets = result
    ? getNextPageOffsets(
        result.steps.count,
        BEFORE_MERGE_STEPS_PAGE_SIZE,
        BEFORE_MERGE_STEPS_PAGE_SIZE
      )
    : [];
  const validationOffsets = result
    ? getNextPageOffsets(
        result.data_validations.count,
        SCHEMA_CHANGE_VALIDATIONS_LIMIT,
        SCHEMA_CHANGE_VALIDATIONS_LIMIT
      )
    : [];

  const nextSteps = useQuery({
    queryKey: schemaChangesQueryKeys.beforeMergeNextSteps({ ...resultKey, offsets: stepOffsets }),
    queryFn:
      enabled && result && stepOffsets.length > 0
        ? () =>
            getBeforeMergeNextSteps({
              branchName,
              resultId: result.id,
              offsets: stepOffsets,
              ...PAGE_LIMITS,
            })
        : skipToken,
    refetchInterval: getPollInterval(result),
  });

  const nextValidations = useQuery({
    queryKey: schemaChangesQueryKeys.beforeMergeNextDataValidations({
      ...resultKey,
      offsets: validationOffsets,
    }),
    queryFn:
      enabled && result && validationOffsets.length > 0
        ? () =>
            getBeforeMergeNextDataValidations({
              branchName,
              resultId: result.id,
              offsets: validationOffsets,
              limit: SCHEMA_CHANGE_VALIDATIONS_LIMIT,
              failingNodesLimit: SCHEMA_CHANGE_FAILING_NODES_LIMIT,
            })
        : skipToken,
    refetchInterval: getPollInterval(result),
  });

  // A page that fails to load fails the whole read, so no step or validation goes missing unseen.
  const failed = [query, nextSteps, nextValidations].find(({ error }) => error);
  const error = failed?.error ?? null;
  const refetch = failed?.refetch ?? query.refetch;
  const isEveryPageRead =
    (stepOffsets.length === 0 || !!nextSteps.data) &&
    (validationOffsets.length === 0 || !!nextValidations.data);
  if (!result || !isEveryPageRead) return { ...query, error, refetch };
  return {
    ...query,
    error,
    refetch,
    data: {
      ...result,
      steps: { ...result.steps, items: [...result.steps.items, ...(nextSteps.data ?? [])] },
      data_validations: {
        ...result.data_validations,
        items: [...result.data_validations.items, ...(nextValidations.data ?? [])],
      },
    } satisfies BeforeMergeResult,
  };
}
