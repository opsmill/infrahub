import {
  type QueryClient,
  queryOptions,
  skipToken,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { LIVE_QUERY_STALE_TIME_MS } from "@/shared/api/query-stale-time";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import { BeforeMergeResultReplacedError } from "@/entities/schema-changes/domain/model/before-merge-result-replaced-error";
import { isImpactPending } from "@/entities/schema-changes/domain/rules/impact-calculation";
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

const STEP_LIMITS = {
  migrationsLimit: SCHEMA_CHANGE_IMPACT_MIGRATIONS_LIMIT,
  validationsLimit: SCHEMA_CHANGE_VALIDATIONS_LIMIT,
  failingNodesLimit: SCHEMA_CHANGE_FAILING_NODES_LIMIT,
};

function getPollInterval(result: BeforeMergeResult | null | undefined): number | false {
  return isImpactPending(result?.status) ? BEFORE_MERGE_RESULT_POLL_INTERVAL_MS : false;
}

/** The result with the first page of its steps and of its data validations. */
export function getBeforeMergeResultQueryOptions({ branchName }: { branchName: string }) {
  return queryOptions({
    queryKey: schemaChangesQueryKeys.beforeMerge({ branchName }),
    queryFn: () =>
      getBeforeMergeResult({
        branchName,
        stepsLimit: BEFORE_MERGE_STEPS_PAGE_SIZE,
        dataValidationsLimit: SCHEMA_CHANGE_VALIDATIONS_LIMIT,
        ...STEP_LIMITS,
      }),
    staleTime: LIVE_QUERY_STALE_TIME_MS,
    refetchInterval: ({ state }) => getPollInterval(state.data),
  });
}

/** A set of later pages that failed to load, with the action that reads the result again. */
export interface BeforeMergeNextPagesError {
  error: Error;
  retry: () => void;
  isRetrying: boolean;
}

/**
 * The result of the check of a merge with the items of every page. Sections receive the first page while later pages load.
 */
export function useGetBeforeMergeResult(
  { branchName }: { branchName: string },
  { enabled }: { enabled: boolean }
) {
  const queryClient = useQueryClient();
  const query = useQuery({ ...getBeforeMergeResultQueryOptions({ branchName }), enabled });
  const result = query.isError ? undefined : query.data;
  const resultId = result?.id;
  const resultRevision = {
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
    queryKey: schemaChangesQueryKeys.beforeMergeNextSteps({
      branchName,
      resultId,
      ...resultRevision,
      offsets: stepOffsets,
    }),
    queryFn:
      enabled && resultId && stepOffsets.length > 0
        ? () =>
            getBeforeMergeNextSteps({
              branchName,
              resultId,
              offsets: stepOffsets,
              limit: BEFORE_MERGE_STEPS_PAGE_SIZE,
              ...STEP_LIMITS,
            })
        : skipToken,
    staleTime: LIVE_QUERY_STALE_TIME_MS,
    refetchInterval: getPollInterval(result),
  });

  const nextValidations = useQuery({
    queryKey: schemaChangesQueryKeys.beforeMergeNextDataValidations({
      branchName,
      resultId,
      ...resultRevision,
      offsets: validationOffsets,
    }),
    queryFn:
      enabled && resultId && validationOffsets.length > 0
        ? () =>
            getBeforeMergeNextDataValidations({
              branchName,
              resultId,
              offsets: validationOffsets,
              limit: SCHEMA_CHANGE_VALIDATIONS_LIMIT,
              failingNodesLimit: SCHEMA_CHANGE_FAILING_NODES_LIMIT,
            })
        : skipToken,
    staleTime: LIVE_QUERY_STALE_TIME_MS,
    refetchInterval: getPollInterval(result),
  });

  return {
    isLoadingSteps: stepOffsets.length > 0 && nextSteps.isPending,
    isLoadingValidations: validationOffsets.length > 0 && nextValidations.isPending,
    data: result
      ? ({
          ...result,
          steps: {
            ...result.steps,
            items: [...result.steps.items, ...(nextSteps.isSuccess ? nextSteps.data : [])],
          },
          data_validations: {
            ...result.data_validations,
            items: [
              ...result.data_validations.items,
              ...(nextValidations.isSuccess ? nextValidations.data : []),
            ],
          },
        } satisfies BeforeMergeResult)
      : result,
    error: query.error,
    refetch: query.refetch,
    nextStepsError: getBeforeMergePageError(queryClient, branchName, nextSteps),
    nextDataValidationsError: getBeforeMergePageError(queryClient, branchName, nextValidations),
  };
}

export function getBeforeMergePageError(
  queryClient: QueryClient,
  branchName: string,
  page: { error: Error | null; isFetching: boolean; refetch: () => Promise<unknown> }
): BeforeMergeNextPagesError | null {
  if (!page.error) return null;
  return {
    error: page.error,
    isRetrying: page.isFetching,
    retry:
      page.error instanceof BeforeMergeResultReplacedError
        ? () => {
            queryClient.invalidateQueries({
              queryKey: schemaChangesQueryKeys.beforeMerge({ branchName }),
              exact: true,
            });
          }
        : () => {
            page.refetch();
          },
  };
}
