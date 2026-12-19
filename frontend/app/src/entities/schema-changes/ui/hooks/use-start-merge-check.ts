import React from "react";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import { useRefreshUntilStarted } from "@/entities/schema-changes/ui/hooks/use-refresh-until-started";
import { useCalculateBeforeMergeResult } from "@/entities/schema-changes/ui/queries/calculate-before-merge-result.mutation";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  BEFORE_MERGE_RESULT_POLL_INTERVAL_MS,
  BEFORE_MERGE_RESULT_START_TIMEOUT_MS,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";

export function useStartMergeCheck(
  branchName: string,
  result: BeforeMergeResult | null | undefined
) {
  const calculate = useCalculateBeforeMergeResult();
  const mark = `${result?.status ?? ""} ${result?.calculated_at ?? ""}`;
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
  return {
    start,
    isNotStarted,
    error: calculate.error,
    isPending: calculate.isPending || isWaitingForCheck,
  };
}
