import React from "react";

import type { CheckType } from "@/shared/api/graphql/generated/types";

import { CHECK_TYPES } from "@/entities/diff/domain/model/check";
import { isValidatorRunning } from "@/entities/diff/domain/rules/check";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";
import { RUN_START_WINDOW_MS } from "@/entities/diff/ui/queries/get-validators.query";

export type RunState = "queued" | "running";

export type RunScope = {
  /** Set for a run of one artifact definition, the only run whose row and cards can show it before the API does. */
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
    : !!scope.checkTypes?.some((type) => type === "ALL" || type === CHECK_TYPES[v.__typename]);

const watchedBy = (run: RunScope & { busyIds: string[] }, validators: ValidatorItem[]) =>
  validators.filter((v) => !run.busyIds.includes(v.id) && covers(run, v));

/** The mutation returns only `ok`, so the page keeps its own record of each run requested, from the press on. */
export function useRunTracker(validators: ValidatorItem[]) {
  const [runs, setRuns] = React.useState<TrackedRun[]>([]);
  const lastId = React.useRef(0);

  // Whether a run has started is known only by comparing polls, so it is kept in state.
  React.useEffect(() => {
    setRuns((current) =>
      current.flatMap((run) => {
        const watched = watchedBy(run, validators);
        if (run.validatorId && watched.length === 0) return [];
        if (watched.some(isValidatorRunning)) return [{ ...run, seenRunning: true }];
        const ended = run.seenRunning || latestCompletionOf(watched) > run.completedAt;
        return ended ? [] : [run];
      })
    );
  }, [validators]);

  // The backend can skip a requested run, so a run it never starts is forgotten when the wait for it ends.
  const nextExpiry = Math.min(
    ...runs.filter((r) => !r.seenRunning).map((r) => r.requestedAt + RUN_START_WINDOW_MS)
  );
  React.useEffect(() => {
    if (!Number.isFinite(nextExpiry)) return;
    const timer = window.setTimeout(
      () =>
        setRuns((current) =>
          current.filter((r) => r.seenRunning || r.requestedAt + RUN_START_WINDOW_MS > nextExpiry)
        ),
      Math.max(0, nextExpiry - Date.now())
    );
    return () => window.clearTimeout(timer);
  }, [nextExpiry]);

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
        lastId.current += 1;
        const covered = validators.filter((v) => covers(scope, v));
        const busy = covered.filter(isValidatorRunning);
        // When every covered validator runs, the run is followed through their current runs.
        const busyIds = busy.length < covered.length ? busy.map((v) => v.id) : [];
        const run = { ...scope, busyIds };
        return {
          ...run,
          id: lastId.current,
          requestedAt,
          completedAt: latestCompletionOf(watchedBy(run, validators)),
          seenRunning: false,
        };
      });
      setRuns((current) => [
        ...current.filter(
          (run) => !run.validatorId || !added.some((a) => a.validatorId === run.validatorId)
        ),
        ...added,
      ]);
      return added.map((run) => run.id);
    },
    forget: (ids: number[]) => setRuns((current) => current.filter((run) => !ids.includes(run.id))),
  };
}
