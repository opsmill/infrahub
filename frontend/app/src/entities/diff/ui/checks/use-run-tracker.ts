import React from "react";

import type { CheckType } from "@/shared/api/graphql/generated/types";

import { CHECK_TYPES } from "@/entities/diff/domain/model/check";
import { isValidatorRunning } from "@/entities/diff/domain/rules/check";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";
import { RUN_START_WINDOW_MS } from "@/entities/diff/ui/queries/get-validators.query";

export type RunState = "queued" | "running";

export type RunScope = {
  /** The artifact validator that a scoped request runs, so its row and cards can show the run at once. */
  validatorId?: string;
  /** The check types that a request without a validator runs; "ALL" runs every type. */
  checkTypes?: CheckType[];
  /** Failed checks that the run retries, for the "Retrying N checks" line; 0 for a run of every check. */
  checkCount: number;
  /** The checks of the validator that the run is limited to. */
  checkIds?: string[];
  failedOnly: boolean;
};

type TrackedRun = RunScope & {
  id: number;
  /** The press that requested the run, shared by the runs of one action. */
  press: number;
  requestedAt: number;
  /** Validators already running at the request, whose current run is an earlier one; none when all of them run. */
  busyIds: string[];
  /** The latest completion of the watched validators at the request; a later one shows a result of the run. */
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

  React.useEffect(() => {
    setRuns((current) => {
      const next = current.flatMap((run) => {
        const watched = watchedBy(run, validators);
        if (run.validatorId && watched.length === 0) return [];
        if (watched.some(isValidatorRunning)) return [{ ...run, seenRunning: true }];
        const ended = run.seenRunning || latestCompletionOf(watched) > run.completedAt;
        return ended ? [] : [run];
      });
      // The backend skips a check type it has nothing to check for, and the pipelines of one press queue their
      // validators together, so a run by check type that another one of its press outlived is not coming.
      const endedPresses = current
        .filter((run) => !run.validatorId && !next.some((n) => n.id === run.id))
        .map((run) => run.press);
      return next.filter(
        (run) => run.seenRunning || run.validatorId || !endedPresses.includes(run.press)
      );
    });
  }, [validators]);

  // A run that the backend never starts is forgotten when the wait for it ends.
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
    /** Runs that the API reports as started and not finished. */
    started: runs.filter((run) => run.seenRunning),
    /** Whether a requested run is not reported by the API yet. */
    hasUnstarted: unstarted.length > 0,
    /** Whether a run that names this validator is not reported by the API yet, to show it on its row. */
    isStarting: (validatorId: string) => unstarted.some((run) => run.validatorId === validatorId),
    /** Whether a requested run will run this validator and is not reported by the API yet. */
    isAwaited: (validator: ValidatorItem) =>
      unstarted.some((run) => !run.busyIds.includes(validator.id) && covers(run, validator)),
    /** A check in a run requested for it is queued until the API reports the run, then running unless it is a full run. */
    runStateOf: (validatorId: string, checkId: string, isFailed: boolean): RunState | undefined => {
      const run = runs.find(
        (r) =>
          r.validatorId === validatorId &&
          (r.checkIds?.includes(checkId) ?? true) &&
          (!r.failedOnly || isFailed)
      );
      if (!run) return undefined;
      if (!run.seenRunning) return "queued";
      // A run of every check of a definition renders only the targets the branch changes, so the API tells which run.
      return run.checkIds || run.failedOnly ? "running" : undefined;
    },
    /** Records the runs of a request and returns their ids, to forget the ones the backend refuses. */
    track: (scopes: RunScope[]) => {
      const requestedAt = Date.now();
      const press = lastId.current + 1;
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
          press,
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
