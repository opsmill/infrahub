import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import React from "react";

import type { CheckType } from "@/shared/api/graphql/generated/types";

import { checkTypeOf, isValidatorRunning } from "@/entities/diff/domain/rules/check";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";
import { requestedRunsKeys } from "@/entities/diff/ui/queries/diff.query-keys";
import { RUN_START_WINDOW_MS } from "@/entities/diff/ui/queries/get-validators.query";

export type RunState = "queued" | "running";

export type RunScope = {
  /** Set for a run of one artifact definition or user validator, the runs whose row and cards can show it before the API does. */
  validatorId?: string;
  /** For a run of whole check types, as the backend has no request for one validator of the other types. */
  checkTypes?: CheckType[];
  /** The failed checks the run retries, for the "Retrying N checks" line; 0 when it is not a retry. */
  checkCount: number;
  checkIds?: string[];
  failedOnly: boolean;
};

type TrackedRun = RunScope & {
  id: number;
  requestedAt: number;
  /** Validators already running at the request, whose current run is an earlier one; none when all of them run. */
  busyIds: string[];
  /** A completion of a watched validator after this time shows a result of the run, even between two polls. */
  completedAt: number;
  seenRunning: boolean;
};

const latestCompletionOf = (validators: ValidatorItem[]) =>
  Math.max(0, ...validators.map((v) => Date.parse(v.completed_at?.value ?? "") || 0));

const covers = (scope: RunScope, v: ValidatorItem) =>
  scope.validatorId
    ? v.id === scope.validatorId
    : !!scope.checkTypes?.some((type) => type === "ALL" || type === checkTypeOf(v));

const watchedBy = (run: RunScope & { busyIds: string[] }, validators: ValidatorItem[]) =>
  validators.filter((v) => !run.busyIds.includes(v.id) && covers(run, v));

const NO_RUNS: TrackedRun[] = [];
const NO_VALIDATORS: ValidatorItem[] = [];

/** The ids only tell apart the runs of one session, which a reload clears with the query cache. */
let lastRunId = 0;

const updateRuns = (
  queryClient: QueryClient,
  proposedChangeId: string,
  update: (current: TrackedRun[]) => TrackedRun[]
) =>
  queryClient.setQueryData<TrackedRun[]>(
    requestedRunsKeys.ofProposedChange(proposedChangeId),
    (current = NO_RUNS) => update(current)
  );

/**
 * The mutation returns only `ok`, so the page keeps its own record of each run requested, from the press on. The
 * record is in the query cache, so a run requested before the engineer leaves the tab still counts when they return.
 */
export function useRunTracker(proposedChangeId: string, loaded: ValidatorItem[] | undefined) {
  const validators = loaded ?? NO_VALIDATORS;
  const queryClient = useQueryClient();
  const queryKey = requestedRunsKeys.ofProposedChange(proposedChangeId);
  // Nothing is fetched: the query only reads the record, and returning it keeps an invalidation from clearing it.
  const { data: runs } = useQuery({
    queryKey,
    queryFn: () => queryClient.getQueryData<TrackedRun[]>(queryKey) ?? NO_RUNS,
    initialData: NO_RUNS,
    staleTime: Number.POSITIVE_INFINITY,
    gcTime: Number.POSITIVE_INFINITY,
  });

  // Whether a run has started is known only by comparing polls, so it is kept in the record.
  React.useEffect(() => {
    // Before the validators load, the runs cannot be followed, so the record waits for them.
    if (!loaded) return;
    updateRuns(queryClient, proposedChangeId, (current) =>
      current.flatMap((run) => {
        const watched = watchedBy(run, loaded);
        if (run.validatorId && watched.length === 0) return [];
        if (watched.some(isValidatorRunning)) return [{ ...run, seenRunning: true }];
        const ended = run.seenRunning || latestCompletionOf(watched) > run.completedAt;
        return ended ? [] : [run];
      })
    );
  }, [queryClient, proposedChangeId, loaded]);

  // The backend can skip a requested run, so a run it never starts is forgotten when the wait for it ends.
  const nextExpiry = Math.min(
    ...runs.filter((r) => !r.seenRunning).map((r) => r.requestedAt + RUN_START_WINDOW_MS)
  );
  React.useEffect(() => {
    if (!Number.isFinite(nextExpiry)) return;
    const timer = window.setTimeout(
      () =>
        updateRuns(queryClient, proposedChangeId, (current) =>
          current.filter((r) => r.seenRunning || r.requestedAt + RUN_START_WINDOW_MS > nextExpiry)
        ),
      Math.max(0, nextExpiry - Date.now())
    );
    return () => window.clearTimeout(timer);
  }, [queryClient, proposedChangeId, nextExpiry]);

  const unstarted = runs.filter((run) => !run.seenRunning);

  return {
    started: runs.filter((run) => run.seenRunning),
    hasUnstarted: unstarted.length > 0,
    isStarting: (validatorId: string) => unstarted.some((run) => run.validatorId === validatorId),
    /** Runs by check type count too, so a second press cannot request the same run before it starts. */
    isAwaited: (validator: ValidatorItem) =>
      unstarted.some((run) => !run.busyIds.includes(validator.id) && covers(run, validator)),
    runStateOf: (
      validatorId: string,
      checkId: string,
      isUnresolved: boolean
    ): RunState | undefined => {
      const run = runs.find(
        (r) =>
          r.validatorId === validatorId &&
          (r.checkIds?.includes(checkId) ?? true) &&
          (!r.failedOnly || isUnresolved)
      );
      if (!run) return undefined;
      if (!run.seenRunning) return "queued";
      // A run of every check of a definition renders only the targets the branch changes, so the API tells which run.
      return run.checkIds || run.failedOnly ? "running" : undefined;
    },
    /** Returns the ids of the runs, to forget the ones the backend refuses. */
    track: (scopes: RunScope[]) => {
      const requestedAt = Date.now();
      const added = scopes.map((scope) => {
        lastRunId += 1;
        const covered = validators.filter((v) => covers(scope, v));
        const busy = covered.filter(isValidatorRunning);
        // When every covered validator runs, the run is followed through their current runs.
        const busyIds = busy.length < covered.length ? busy.map((v) => v.id) : [];
        const run = { ...scope, busyIds };
        return {
          ...run,
          id: lastRunId,
          requestedAt,
          completedAt: latestCompletionOf(watchedBy(run, validators)),
          seenRunning: false,
        };
      });
      updateRuns(queryClient, proposedChangeId, (current) => [
        ...current.filter(
          (run) => !run.validatorId || !added.some((a) => a.validatorId === run.validatorId)
        ),
        ...added,
      ]);
      return added.map((run) => run.id);
    },
    forget: (ids: number[]) =>
      updateRuns(queryClient, proposedChangeId, (current) =>
        current.filter((run) => !ids.includes(run.id))
      ),
  };
}
