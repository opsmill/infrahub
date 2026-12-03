import React from "react";

import { isValidatorRunning, type ValidatorItem } from "@/entities/diff/domain/model/check";
import { RUN_START_WINDOW_MS } from "@/entities/diff/ui/queries/get-validators.query";

type TrackedRun = {
  validatorId: string;
  /** Failed checks that the run retries, for the "Retrying N checks" line; 0 for a run of every check. */
  checkCount: number;
  /** The checks the run is limited to, when it was started from cards. */
  checkIds?: string[];
  /** Whether the run renders only the failed checks again. */
  failedOnly: boolean;
  requestedAt: number;
  /** The validator's last completion when the request was sent; a new one means the run already finished. */
  completedAt: string;
  seenRunning: boolean;
};

/** The mutation returns only `ok`, so the page keeps its own record of what the engineer retried. */
export function useRetryTracker(validators: ValidatorItem[]) {
  const [retries, setRetries] = React.useState<TrackedRun[]>([]);

  React.useEffect(() => {
    setRetries((current) =>
      current.flatMap((retry) => {
        const validator = validators.find((v) => v.id === retry.validatorId);
        if (!validator) return [];
        if (isValidatorRunning(validator)) return [{ ...retry, seenRunning: true }];
        const finished = retry.seenRunning || validator.completed_at?.value !== retry.completedAt;
        return finished ? [] : [retry];
      })
    );
  }, [validators]);

  // A retry that never starts, or that finishes between two polls, is forgotten when the wait for it ends.
  const nextExpiry = Math.min(
    ...retries.filter((r) => !r.seenRunning).map((r) => r.requestedAt + RUN_START_WINDOW_MS)
  );
  React.useEffect(() => {
    if (!Number.isFinite(nextExpiry)) return;
    const timer = window.setTimeout(
      () =>
        setRetries((current) =>
          current.filter((r) => r.seenRunning || r.requestedAt + RUN_START_WINDOW_MS > nextExpiry)
        ),
      Math.max(0, nextExpiry - Date.now())
    );
    return () => window.clearTimeout(timer);
  }, [nextExpiry]);

  return {
    /** Retries whose validator has started and not finished yet. */
    retries: retries.filter((retry) => retry.seenRunning),
    /** A run was requested for this validator and the backend has not queued it yet. */
    isStarting: (validatorId: string) =>
      retries.some((retry) => retry.validatorId === validatorId && !retry.seenRunning),
    /** Whether a check waits for a run requested for it that the backend has not queued yet. */
    isQueued: (validatorId: string, checkId: string, isFailed: boolean) =>
      retries.some(
        (retry) =>
          retry.validatorId === validatorId &&
          !retry.seenRunning &&
          (retry.checkIds ? retry.checkIds.includes(checkId) : !retry.failedOnly || isFailed)
      ),
    track: (
      added: {
        validatorId: string;
        checkCount: number;
        checkIds?: string[];
        failedOnly: boolean;
      }[]
    ) => {
      const requestedAt = Date.now();
      const completedAtOf = (id: string) =>
        validators.find((v) => v.id === id)?.completed_at?.value ?? "";
      setRetries((current) => [
        ...current.filter((retry) => !added.some((a) => a.validatorId === retry.validatorId)),
        ...added.map((a) => ({
          ...a,
          requestedAt,
          completedAt: completedAtOf(a.validatorId),
          seenRunning: false,
        })),
      ]);
    },
  };
}
