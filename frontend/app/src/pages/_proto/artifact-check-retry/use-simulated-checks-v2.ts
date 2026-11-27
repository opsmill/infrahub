// PROTOTYPE design-jam artifact-check-retry
// Frozen after rev 2: copy to use-simulated-checks-v3.ts to change it, so older revisions keep their behaviour.
// Adds forced renders ("Render again") and re-running one check type to v1.
// Stands in for the run-check mutation and for polling the validator list; the timings are not design values.

import { useEffect, useRef, useState } from "react";

import {
  type DatasetName,
  isUnresolved,
  loadDataset,
  type ProtoCheck,
  type ProtoValidator,
} from "./fixtures-v1";

export const OUTCOMES = [
  "Retried artifacts pass",
  "Some fail again",
  "Backend rejects the retry",
] as const;
export type Outcome = (typeof OUTCOMES)[number];

/** A failed task tagged with the proposed change, as the Tasks tab would list it. */
export type RejectedTask = {
  id: string;
  validatorId: string;
  title: string;
  message: string;
  at: number;
};

export type RetryScope = { validatorId?: string; checkIds?: string[] };

const QUEUED_MS = 700;
const STEP_MS = 450;
const STEPS = 6;
/** Targets the branch changes, for "run changed artifacts again": the first targets of the definition. */
const CHANGED_TARGETS = 150;

const definitionName = (v: ProtoValidator) => v.definition?.name ?? v.label;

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

  const updateValidator = (id: string, fn: (v: ProtoValidator) => ProtoValidator) =>
    setDataset((d) => ({ ...d, validators: d.validators.map((v) => (v.id === id ? fn(v) : v)) }));

  const reject = (validator: ProtoValidator, message: string) =>
    later(1200, () =>
      setRejections((r) => [
        ...r,
        {
          id: `${validator.id}-${Date.now()}`,
          validatorId: validator.id,
          title: `Validating generation of artifacts for ${definitionName(validator)}`,
          message,
          at: Date.now(),
        },
      ])
    );

  /** Re-render `checkIds` of one validator in STEPS batches; `failAgain` decides which stay failed. */
  const render = (
    validatorId: string,
    checkIds: Set<string>,
    failAgain: (i: number) => boolean
  ) => {
    const wasUnresolved = new Set(
      (dataset.validators.find((v) => v.id === validatorId)?.checks ?? [])
        .filter((c) => checkIds.has(c.id) && isUnresolved(c))
        .map((c) => c.id)
    );
    updateValidator(validatorId, (v) => ({
      ...v,
      state: "queued",
      checks: v.checks.map((c) =>
        checkIds.has(c.id) ? { ...c, conclusion: null, retryResult: undefined } : c
      ),
    }));
    later(QUEUED_MS, () =>
      updateValidator(validatorId, (v) => ({ ...v, state: "in_progress", completedAt: null }))
    );
    const ordered = [...checkIds];
    for (let step = 1; step <= STEPS; step++) {
      later(QUEUED_MS + step * STEP_MS, () => {
        const done = new Set(ordered.slice(0, Math.ceil((ordered.length * step) / STEPS)));
        updateValidator(validatorId, (v) => {
          const checks = v.checks.map((c, i) => {
            if (!done.has(c.id) || c.conclusion !== null) return c;
            const failed = failAgain(i);
            return {
              ...c,
              conclusion: failed ? ("failure" as const) : ("success" as const),
              severity: failed ? ("error" as const) : ("success" as const),
              message: failed ? c.message : "Artifact rendered successfully",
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

  const failAgain = (i: number) => outcome === "Some fail again" && i % 3 === 0;

  const retryFailed = ({ validatorId, checkIds }: RetryScope = {}) => {
    const targets = dataset.validators.filter(
      (v) =>
        v.kind === "CoreArtifactValidator" &&
        (validatorId ? v.id === validatorId : v.state !== "completed" || v.conclusion !== "success")
    );
    for (const validator of targets) {
      if (validator.state !== "completed") {
        reject(
          validator,
          `The previous artifact checks of ${definitionName(validator)} did not complete. Run the artifact checks again.`
        );
        continue;
      }
      if (outcome === "Backend rejects the retry") {
        reject(
          validator,
          `No failed artifact check was found for ${definitionName(validator)}. Run the artifact checks again.`
        );
        continue;
      }
      const ids = new Set(
        validator.checks
          .filter((c) => isUnresolved(c) && (!checkIds || checkIds.includes(c.id)))
          .map((c) => c.id)
      );
      if (ids.size > 0) render(validator.id, ids, failAgain);
    }
  };

  const runChanged = (validatorId: string) => {
    const validator = dataset.validators.find((v) => v.id === validatorId);
    if (!validator) return;
    const ids = new Set(validator.checks.slice(0, CHANGED_TARGETS).map((c) => c.id));
    render(validatorId, ids, failAgain);
  };

  const runAll = () => {
    for (const validator of dataset.validators) {
      if (validator.kind === "CoreArtifactValidator") {
        const ids = new Set(
          validator.checks.filter((c, i) => isUnresolved(c) || i < CHANGED_TARGETS).map((c) => c.id)
        );
        render(validator.id, ids, failAgain);
      } else {
        updateValidator(validator.id, (v) => ({ ...v, state: "in_progress", completedAt: null }));
        later(QUEUED_MS + STEPS * STEP_MS, () =>
          updateValidator(validator.id, (v) => ({
            ...v,
            state: "completed",
            completedAt: new Date().toISOString(),
          }))
        );
      }
    }
  };

  /** Forced render: the given checks, or every check of the validator, whatever their result. */
  const renderTargets = (validatorId: string, checkIds?: string[]) => {
    const validator = dataset.validators.find((v) => v.id === validatorId);
    if (!validator) return;
    const ids = new Set(checkIds ?? validator.checks.map((c) => c.id));
    render(validatorId, ids, failAgain);
  };

  /** Re-run every validator of one check type, as `check_type: <kind>` does. */
  const runKind = (kind: ProtoValidator["kind"]) => {
    for (const validator of dataset.validators.filter((v) => v.kind === kind)) {
      updateValidator(validator.id, (v) => ({ ...v, state: "in_progress", completedAt: null }));
      later(QUEUED_MS + STEPS * STEP_MS, () =>
        updateValidator(validator.id, (v) => ({
          ...v,
          state: "completed",
          completedAt: new Date().toISOString(),
        }))
      );
    }
  };

  const dismissRejection = (id: string) => setRejections((r) => r.filter((x) => x.id !== id));

  return {
    isAuthenticated: dataset.isAuthenticated,
    validators: dataset.validators,
    rejections,
    retryFailed,
    runChanged,
    runAll,
    renderTargets,
    runKind,
    dismissRejection,
  };
}

export type SimulatedChecks = ReturnType<typeof useSimulatedChecks>;
