// PROTOTYPE design-jam artifact-check-retry
// Frozen after split rev 4: copy to use-simulated-checks-v6.ts to change it, so older revisions keep their behaviour.
// Same model as v4 on the data of fixtures-v3, plus the two actions of a category of the list; a check without
// steps that runs again finds the same failures and marks them failed again.

import { useEffect, useRef, useState } from "react";

import {
  type DatasetName,
  isUnresolved,
  KIND_LABELS,
  loadDataset,
  type ProtoCheck,
  type ProtoValidator,
  STEP_KINDS,
  type ValidatorKind,
} from "./fixtures-v3";
import { OUTCOMES, type Outcome, type RejectedTask } from "./use-simulated-checks-v2";

export { OUTCOMES, type Outcome, type RejectedTask };

const QUEUED_MS = 700;
const STEP_MS = 450;
const STEPS = 6;
/** Artifacts the branch changes, for an ordinary run of a definition: its first targets. */
const CHANGED_ARTIFACTS = 150;

export const hasSteps = (v: ProtoValidator) => STEP_KINDS.includes(v.kind);
const nameOf = (v: ProtoValidator) => v.definition?.name ?? v.label;
const typeOf = (v: ProtoValidator) => KIND_LABELS[v.kind].toLowerCase();
const conclude = (checks: ProtoCheck[]) =>
  checks.some((c) => c.conclusion !== "success") ? "failure" : "success";

export function useSimulatedChecks(datasetName: DatasetName, outcome: Outcome) {
  const [dataset, setDataset] = useState(() => loadDataset(datasetName));
  const [rejections, setRejections] = useState<RejectedTask[]>([]);
  const timers = useRef<number[]>([]);

  useEffect(() => {
    for (const t of timers.current) window.clearTimeout(t);
    timers.current = [];
    setDataset(loadDataset(datasetName));
    setRejections([]);
  }, [datasetName]);

  useEffect(() => () => timers.current.forEach((t) => window.clearTimeout(t)), []);

  const later = (ms: number, fn: () => void) => {
    timers.current.push(window.setTimeout(fn, ms));
  };

  const find = (id: string) => dataset.validators.find((v) => v.id === id);

  const updateValidator = (id: string, fn: (v: ProtoValidator) => ProtoValidator) =>
    setDataset((d) => ({ ...d, validators: d.validators.map((v) => (v.id === id ? fn(v) : v)) }));

  const reject = (validator: ProtoValidator, message: string) =>
    later(1200, () =>
      setRejections((r) => [
        ...r,
        {
          id: `${validator.id}-${Date.now()}`,
          validatorId: validator.id,
          title: nameOf(validator),
          message,
          at: Date.now(),
        },
      ])
    );

  const failAgain = (i: number) => outcome === "Some fail again" && i % 3 === 0;

  /** Run `checkIds` of a validator with steps again, in STEPS batches. */
  const runSteps = (validator: ProtoValidator, checkIds: Set<string>) => {
    const wasUnresolved = new Set(
      validator.checks.filter((c) => checkIds.has(c.id) && isUnresolved(c)).map((c) => c.id)
    );
    updateValidator(validator.id, (v) => ({
      ...v,
      state: "queued",
      checks: v.checks.map((c) =>
        checkIds.has(c.id) ? { ...c, conclusion: null, retryResult: undefined } : c
      ),
    }));
    later(QUEUED_MS, () =>
      updateValidator(validator.id, (v) => ({ ...v, state: "in_progress", completedAt: null }))
    );
    const ordered = [...checkIds];
    for (let step = 1; step <= STEPS; step++) {
      later(QUEUED_MS + step * STEP_MS, () => {
        const done = new Set(ordered.slice(0, Math.ceil((ordered.length * step) / STEPS)));
        updateValidator(validator.id, (v) => {
          const checks = v.checks.map((c, i) => {
            if (!done.has(c.id) || c.conclusion !== null) return c;
            const failed = failAgain(i);
            return {
              ...c,
              conclusion: failed ? ("failure" as const) : ("success" as const),
              severity: failed ? ("error" as const) : ("success" as const),
              retryResult: wasUnresolved.has(c.id)
                ? failed
                  ? ("failed" as const)
                  : ("passed" as const)
                : undefined,
            };
          });
          const finished = step === STEPS;
          return {
            ...v,
            checks,
            state: finished ? "completed" : "in_progress",
            conclusion: finished ? conclude(checks) : v.conclusion,
            completedAt: finished ? new Date().toISOString() : null,
          };
        });
      });
    }
  };

  /** A check without steps (data, schema, repository) runs as a whole and finds the same result. */
  const runWhole = (validator: ProtoValidator) => {
    updateValidator(validator.id, (v) => ({ ...v, state: "in_progress", completedAt: null }));
    later(QUEUED_MS + STEPS * STEP_MS, () =>
      updateValidator(validator.id, (v) => ({
        ...v,
        state: "completed",
        completedAt: new Date().toISOString(),
        checks: v.checks.map((c) =>
          isUnresolved(c) ? { ...c, retryResult: "failed" as const } : c
        ),
      }))
    );
  };

  /** Retry what failed in one check; checks without steps run as a whole. */
  const retryFailed = (validatorId: string, checkIds?: string[]) => {
    const validator = find(validatorId);
    if (!validator) return;
    if (validator.state !== "completed") {
      reject(
        validator,
        `The previous ${typeOf(validator)} checks of ${nameOf(validator)} did not complete. Run the ${typeOf(validator)} checks again.`
      );
      return;
    }
    if (!hasSteps(validator)) {
      runWhole(validator);
      return;
    }
    if (outcome === "Backend rejects the retry") {
      reject(
        validator,
        `No failed ${typeOf(validator)} check was found for ${nameOf(validator)}. Run the ${typeOf(validator)} checks again.`
      );
      return;
    }
    const ids = new Set(
      validator.checks
        .filter((c) => isUnresolved(c) && (!checkIds || checkIds.includes(c.id)))
        .map((c) => c.id)
    );
    if (ids.size > 0) runSteps(validator, ids);
  };

  /** Run one check again: artifacts render what the branch changes, other checks run every step. */
  const runAgain = (validatorId: string) => {
    const validator = find(validatorId);
    if (!validator) return;
    if (!hasSteps(validator)) {
      runWhole(validator);
      return;
    }
    const steps =
      validator.kind === "CoreArtifactValidator"
        ? validator.checks.slice(0, CHANGED_ARTIFACTS)
        : validator.checks;
    runSteps(validator, new Set(steps.map((c) => c.id)));
  };

  /** Run the given steps, or every step of the check, whatever their result. */
  const runStepsAgain = (validatorId: string, checkIds?: string[]) => {
    const validator = find(validatorId);
    if (!validator) return;
    runSteps(validator, new Set(checkIds ?? validator.checks.map((c) => c.id)));
  };

  const failing = (v: ProtoValidator) => v.state === "completed" && v.conclusion === "failure";

  const retryFailedOfKind = (kind: ValidatorKind) => {
    for (const v of dataset.validators.filter((x) => x.kind === kind && failing(x))) {
      retryFailed(v.id);
    }
  };
  const runKind = (kind: ValidatorKind) => {
    for (const v of dataset.validators.filter((x) => x.kind === kind)) runAgain(v.id);
  };
  const retryAllFailed = () => {
    for (const v of dataset.validators.filter(failing)) retryFailed(v.id);
  };
  const retryFailedIn = (kinds: ValidatorKind[]) => {
    for (const v of dataset.validators.filter((x) => kinds.includes(x.kind) && failing(x))) {
      retryFailed(v.id);
    }
  };
  const runIn = (kinds: ValidatorKind[]) => {
    for (const v of dataset.validators.filter((x) => kinds.includes(x.kind))) runAgain(v.id);
  };
  const runAll = () => {
    for (const v of dataset.validators) runAgain(v.id);
  };

  const dismissRejection = (id: string) => setRejections((r) => r.filter((x) => x.id !== id));

  return {
    isAuthenticated: dataset.isAuthenticated,
    validators: dataset.validators,
    rejections,
    retryFailed,
    runAgain,
    runStepsAgain,
    retryFailedOfKind,
    runKind,
    retryAllFailed,
    retryFailedIn,
    runIn,
    runAll,
    dismissRejection,
  };
}

export type SimulatedChecks = ReturnType<typeof useSimulatedChecks>;
