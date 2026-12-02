import { useEffect, useState } from "react";

import { CHECKS_POLL_INTERVAL_MS, isValidatorRunning } from "@/entities/diff/domain/model/check";

import type { ValidatorItem } from "./checks-model";

/** A retry the backend refuses before it queues the validator never runs, so its record expires. */
const RETRY_START_TIMEOUT_MS = 60_000;

type TrackedRetry = {
  validatorId: string;
  checkCount: number;
  requestedAt: number;
  seenRunning: boolean;
};

/**
 * Validators that run because the engineer retried their failures, with the number of checks retried, so the page
 * can say what is retrying and what only waits. The mutation returns only `ok`, so the record stays on the client.
 */
export function useRetryTracker(validators: ValidatorItem[], refetchValidators: () => unknown) {
  const [retries, setRetries] = useState<TrackedRetry[]>([]);
  const isWaitingForStart = retries.some((retry) => !retry.seenRunning);

  // The list polls only while a validator runs, so it also refetches until a retried validator has started.
  useEffect(() => {
    if (!isWaitingForStart) return;
    const timer = window.setInterval(refetchValidators, CHECKS_POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [isWaitingForStart, refetchValidators]);

  useEffect(() => {
    const now = Date.now();
    setRetries((current) =>
      current.flatMap((retry) => {
        const validator = validators.find((v) => v.id === retry.validatorId);
        if (!validator) return [];
        if (isValidatorRunning(validator)) return [{ ...retry, seenRunning: true }];
        if (retry.seenRunning || now - retry.requestedAt > RETRY_START_TIMEOUT_MS) return [];
        return [retry];
      })
    );
  }, [validators]);

  return {
    retries: retries.filter((retry) => retry.seenRunning),
    track: (added: { validatorId: string; checkCount: number }[]) => {
      const requestedAt = Date.now();
      setRetries((current) => [
        ...current.filter((retry) => !added.some((a) => a.validatorId === retry.validatorId)),
        ...added.map((a) => ({ ...a, requestedAt, seenRunning: false })),
      ]);
    },
  };
}
