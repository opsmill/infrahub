import { type QueryClient, skipToken, useQuery, useQueryClient } from "@tanstack/react-query";
import React from "react";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";

import { getAllBranchesQueryOptions } from "@/entities/branches/ui/queries/get-branches.query";
import { isValidatorRunning } from "@/entities/diff/domain/rules/check";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";
import { canStartMergeCheck } from "@/entities/schema-changes/domain/rules/can-start-merge-check";
import { getBeforeMergeResultQueryOptions } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";
import { BEFORE_MERGE_RESULT_POLL_INTERVAL_MS } from "@/entities/schema-changes/ui/queries/schema-changes.constants";

import { proposedChangeValidatorsKeys, requestedRunsKeys } from "./diff.query-keys";
import { CHECKS_POLL_INTERVAL_MS, getValidatorsQueryOptions } from "./get-validators.query";

interface PreMergeRun {
  branchName: string;
  completed: Record<string, string | null | undefined>;
  synced?: boolean | null;
  previousId?: string;
  wasRunning: boolean;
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
    .catch(() => client.getQueryData(options.queryKey));
  return {
    branchName,
    completed,
    synced: branch?.sync_with_git,
    stopped: branch && !canStartMergeCheck(branch.status) ? "ineligible" : undefined,
    previousId: previous?.id,
    wasRunning: previous?.status === SchemaChangeImpactStatus.RUNNING,
    unavailable: previous === undefined,
  };
}

export function usePreMergeRun(proposedChangeId: string) {
  return useQuery<PreMergeRun | null>({
    queryKey: requestedRunsKeys.preMerge(proposedChangeId),
    queryFn: skipToken,
    initialData: null,
  }).data;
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
  const run = usePreMergeRun(proposedChangeId);
  const active = run?.branchName === branchName && !run.stopped;
  const { data: result } = useQuery({
    ...getBeforeMergeResultQueryOptions({ branchName }),
    enabled: active,
    refetchInterval: BEFORE_MERGE_RESULT_POLL_INTERVAL_MS,
  });
  const { data: validators } = useQuery({
    ...getValidatorsQueryOptions({ proposedChangeId }),
    enabled: active && !!run.synced,
    refetchInterval: CHECKS_POLL_INTERVAL_MS,
  });
  React.useEffect(() => {
    if (!run || run.branchName !== branchName) return;
    const key = requestedRunsKeys.preMerge(proposedChangeId);
    if (
      result &&
      result.status !== SchemaChangeImpactStatus.RUNNING &&
      (run.wasRunning || (!run.unavailable && result.id !== run.previousId))
    ) {
      client.setQueryData(key, null);
      return;
    }
    if (result?.status === SchemaChangeImpactStatus.RUNNING) {
      if (!run.wasRunning)
        client.setQueryData(key, { ...run, wasRunning: true, stopped: undefined });
      return;
    }
    if (run.stopped) return;
    if (run.synced && validators && hasNewGitConflict(validators, run.completed)) {
      client.setQueryData(key, { ...run, stopped: "conflict" });
      return;
    }
    const timer = window.setTimeout(
      () => client.setQueryData(key, { ...run, stopped: "timeout" }),
      Math.max(0, run.expiresAt - Date.now())
    );
    return () => window.clearTimeout(timer);
  }, [run, result, validators, client, branchName, proposedChangeId]);
}
