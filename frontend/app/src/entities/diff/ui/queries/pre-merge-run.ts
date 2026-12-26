import { type QueryClient, skipToken, useQuery, useQueryClient } from "@tanstack/react-query";
import React from "react";

import { getAllBranchesQueryOptions } from "@/entities/branches/ui/queries/get-branches.query";
import { isValidatorRunning } from "@/entities/diff/domain/rules/check";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";
import { canStartMergeCheck } from "@/entities/schema-changes/domain/rules/can-start-merge-check";
import { isImpactPending } from "@/entities/schema-changes/domain/rules/impact-calculation";
import { getBeforeMergeResultQueryOptions } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";
import { BEFORE_MERGE_RESULT_POLL_INTERVAL_MS } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

import { proposedChangeValidatorsKeys, requestedRunsKeys } from "./diff.query-keys";
import {
  CHECKS_POLL_INTERVAL_MS,
  getValidatorsQueryOptions,
  RUN_START_WINDOW_MS,
} from "./get-validators.query";

interface PreMergeRun {
  branchName: string;
  completed: Record<string, string | null | undefined>;
  synced?: boolean | null;
  previousId?: string;
  wasRunning: boolean;
  watchingForReplacement?: boolean;
  unavailable: boolean;
  expiresAt: number;
  stopped?: "conflict" | "timeout" | "ineligible";
}

export async function capturePreMergeRun(
  client: QueryClient,
  proposedChangeId: string,
  branchName: string
): Promise<Omit<PreMergeRun, "expiresAt">> {
  const validators =
    client.getQueryData<ValidatorItem[]>(
      proposedChangeValidatorsKeys.allWithinProposedChange(proposedChangeId)
    ) ?? [];
  const completed = Object.fromEntries(
    validators
      .filter((v) => v.__typename === "CoreRepositoryValidator")
      .map((v) => [v.id, v.completed_at?.value])
  );
  const branch = client
    .getQueryData(getAllBranchesQueryOptions().queryKey)
    ?.find((b) => b.name === branchName);
  const options = getBeforeMergeResultQueryOptions({ branchName });
  // A failed baseline read must not prevent the other checks from running.
  const previous = await client
    .fetchQuery({ ...options, staleTime: 0, retry: false })
    .catch(() => undefined);
  return {
    branchName,
    completed,
    synced: branch?.sync_with_git,
    stopped: branch && !canStartMergeCheck(branch.status) ? "ineligible" : undefined,
    previousId: previous?.id,
    wasRunning: isImpactPending(previous?.status),
    unavailable: previous === undefined,
  };
}

function useTrackedRun(proposedChangeId: string) {
  return useQuery<PreMergeRun | null>({
    queryKey: requestedRunsKeys.preMerge(proposedChangeId),
    queryFn: skipToken,
    initialData: null,
  }).data;
}

export function usePreMergeRun(proposedChangeId: string) {
  const run = useTrackedRun(proposedChangeId);
  return run?.watchingForReplacement ? null : run;
}

function hasNewGitConflict(validators: ValidatorItem[], completed: PreMergeRun["completed"]) {
  return validators.some(
    (v) =>
      v.__typename === "CoreRepositoryValidator" &&
      !isValidatorRunning(v) &&
      v.git_conflicts.count > 0 &&
      !!v.completed_at?.value &&
      v.completed_at.value !== completed[v.id]
  );
}

export function useWatchPreMergeRun(branchName: string, proposedChangeId: string) {
  const client = useQueryClient();
  const run = useTrackedRun(proposedChangeId);
  const active = run?.branchName === branchName && !run.stopped;
  // A slow pipeline can still replace the result. Check at the validator cadence for one more start window.
  const followUp = run?.branchName === branchName && run.stopped === "timeout";
  const { data: result, isError } = useQuery({
    ...getBeforeMergeResultQueryOptions({ branchName }),
    enabled: active || followUp,
    refetchInterval: () => {
      if (active) return BEFORE_MERGE_RESULT_POLL_INTERVAL_MS;
      return followUp && Date.now() < run.expiresAt + RUN_START_WINDOW_MS
        ? CHECKS_POLL_INTERVAL_MS
        : false;
    },
  });
  const { data: validators } = useQuery({
    ...getValidatorsQueryOptions({ proposedChangeId }),
    enabled: active && !!run.synced,
    refetchInterval: CHECKS_POLL_INTERVAL_MS,
  });
  React.useEffect(() => {
    if (!run || run.branchName !== branchName) return;
    const key = requestedRunsKeys.preMerge(proposedChangeId);
    const expire = () => {
      const timer = window.setTimeout(
        () =>
          client.setQueryData(key, { ...run, watchingForReplacement: false, stopped: "timeout" }),
        Math.max(0, run.expiresAt - Date.now())
      );
      return () => window.clearTimeout(timer);
    };
    const pending = isImpactPending(result?.status);
    const replaced = result && !run.unavailable && result.id !== run.previousId;
    if (run.unavailable && result !== undefined && !isError) {
      // The first successful read establishes a baseline. Only a later replacement confirms a new check.
      client.setQueryData(key, {
        ...run,
        previousId: result?.id,
        unavailable: false,
        wasRunning: pending,
      });
      return;
    }
    if (run.stopped === "conflict" || run.stopped === "ineligible") {
      if (replaced) client.setQueryData(key, null);
      return;
    }
    if (run.synced && validators && hasNewGitConflict(validators, run.completed)) {
      client.setQueryData(key, {
        ...run,
        previousId: result?.id ?? run.previousId,
        unavailable: result === undefined && run.unavailable,
        wasRunning: false,
        watchingForReplacement: false,
        stopped: "conflict",
      });
      return;
    }
    if (run.stopped === "timeout" && !replaced) return;
    if (run.watchingForReplacement && !replaced) return expire();
    if (result && !pending && (run.wasRunning || replaced)) {
      // The previous calculation can finish before the pipeline requests its own or reports a Git conflict.
      client.setQueryData(
        key,
        result.id === run.previousId ? { ...run, watchingForReplacement: true } : null
      );
      return;
    }
    if (pending && (run.wasRunning || !isError)) {
      if (!run.wasRunning || run.stopped)
        client.setQueryData(key, { ...run, wasRunning: true, stopped: undefined });
      return;
    }
    return expire();
  }, [run, result, isError, validators, client, branchName, proposedChangeId]);
}
