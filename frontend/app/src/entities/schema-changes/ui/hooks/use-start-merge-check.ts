import { useQueryClient } from "@tanstack/react-query";
import React from "react";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import { useRefreshUntilStarted } from "@/entities/schema-changes/ui/hooks/use-refresh-until-started";
import { useCalculateBeforeMergeResult } from "@/entities/schema-changes/ui/queries/calculate-before-merge-result.mutation";
import { getBeforeMergeResultQueryOptions } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";
import { getStagedSchemaChangeQueryOptions } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  BEFORE_MERGE_RESULT_POLL_INTERVAL_MS,
  BEFORE_MERGE_RESULT_START_TIMEOUT_MS,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export function useStartMergeCheck(
  branchName: string,
  result: BeforeMergeResult | null | undefined
) {
  const client = useQueryClient();
  const calculate = useCalculateBeforeMergeResult();
  const mark = `${result?.id ?? ""} ${result?.status ?? ""}`;
  const [isNotStarted, setIsNotStarted] = React.useState(false);
  const [lastMark, setLastMark] = React.useState(mark);
  // The check that was already waiting or running has ended once the result changes to another state.
  if (mark !== lastMark) {
    setLastMark(mark);
    if (result?.status !== SchemaChangeImpactStatus.RUNNING) setIsNotStarted(false);
  }
  const { waitForStart, isWaiting: isWaitingForCheck } = useRefreshUntilStarted({
    mark,
    queryKey: schemaChangesQueryKeys.beforeMerge({ branchName }),
    intervalMs: BEFORE_MERGE_RESULT_POLL_INTERVAL_MS,
    timeoutMs: BEFORE_MERGE_RESULT_START_TIMEOUT_MS,
  });
  const start = () => {
    setIsNotStarted(false);
    calculate.mutate(
      { branchName },
      {
        onSuccess: ({ started }) => {
          if (started) waitForStart();
          else setIsNotStarted(true);
        },
      }
    );
  };
  const refreshAfterRebase = async () => {
    // The end of a rebase refetches every query on screen, so this waits for those requests instead of repeating them.
    await client.refetchQueries(
      { queryKey: schemaChangesQueryKeys.branch(branchName), fetchStatus: "fetching" },
      { cancelRefetch: false }
    );
    if (!result || calculate.isPending || isWaitingForCheck) return;

    const refreshed = client.getQueryState(
      getBeforeMergeResultQueryOptions({ branchName }).queryKey
    );
    const staged = client.getQueryState(getStagedSchemaChangeQueryOptions({ branchName }).queryKey);
    if (
      refreshed?.status !== "success" ||
      refreshed.isInvalidated ||
      staged?.status !== "success" ||
      staged.isInvalidated ||
      staged.data !== null
    ) {
      return;
    }

    const current = refreshed.data;
    if (
      current?.id === result.id &&
      current.status === SchemaChangeImpactStatus.DONE &&
      (current.out_of_date || current.data_changed)
    ) {
      start();
    }
  };
  return {
    start,
    refreshAfterRebase,
    isNotStarted,
    error: calculate.error,
    isPending: calculate.isPending || isWaitingForCheck,
  };
}
