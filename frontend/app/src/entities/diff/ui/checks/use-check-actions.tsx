import React from "react";
import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Link } from "@/shared/components/ui/link";

import {
  type Category,
  CHECK_TYPES,
  type CheckItem,
  canRetry,
  checkTypesRunBy,
  checkTypesToRun,
  failedCountOf,
  isArtifactValidator,
  isUnresolved,
  isValidatorRunning,
  type ValidatorItem,
  type ValidatorKind,
} from "@/entities/diff/domain/model/check";
import type { RunCheckParams } from "@/entities/diff/domain/use-cases/run-check";
import { useRunCheckMutation } from "@/entities/diff/ui/queries/run-check.mutation";
import { getProposedChangeDetailsUrl } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";

import type { ScopeAction } from "./checks-actions";
import { formatCount, nameOf, plural, RUN_KIND_DESCRIPTIONS, sumOf, targetOf } from "./checks-text";
import { useRetryTracker } from "./use-retry-tracker";

const SIGNED_OUT = "Sign in to run checks";
const NOT_OPEN = "Only an open proposed change can run checks";
/** A failed-only retry of a definition whose previous run has not finished is refused by the backend. */
const WAIT_FOR_RUN = "Wait for the current run to finish";
const NOTHING_FAILED = "Nothing failed";
const SENDING = "Sending the request…";
const RENDERS_FAILED = "Renders only the failed artifacts again";
const CATEGORY_RUN_DESCRIPTIONS: Record<string, string> = {
  artifacts: RUN_KIND_DESCRIPTIONS.CoreArtifactValidator,
  user: RUN_KIND_DESCRIPTIONS.CoreUserValidator,
  system: "Runs all system checks and user-defined checks again",
};

type RunRequest = Omit<RunCheckParams, "proposedChangeId">;

function toastStarted(message: string, proposedChangeId: string) {
  toast(
    <Alert
      type={ALERT_TYPES.INFO}
      message={
        <>
          {message}{" "}
          <Link to={getProposedChangeDetailsUrl(proposedChangeId, "tasks")} className="underline">
            View the tasks
          </Link>
        </>
      }
    />
  );
}

export function useCheckActions({
  proposedChangeId,
  validators,
  isAuthenticated,
  isProposedChangeOpen,
  onRunRequested,
}: {
  proposedChangeId: string;
  validators: ValidatorItem[];
  isAuthenticated: boolean;
  isProposedChangeOpen: boolean;
  /** Called when the backend accepted at least one request; `fromCard` is true for the action of one check. */
  onRunRequested: (fromCard: boolean) => void;
}) {
  const tracker = useRetryTracker(validators);
  const { mutateAsync } = useRunCheckMutation();
  const [pendingKeys, setPendingKeys] = React.useState<string[]>([]);
  const [confirmRunAll, setConfirmRunAll] = React.useState<ValidatorItem>();
  const blocked = isAuthenticated ? (isProposedChangeOpen ? undefined : NOT_OPEN) : SIGNED_OUT;

  /** Returns the requests the backend accepted; the GraphQL client shows the backend's message for a refusal. */
  const send = async (
    key: string,
    requests: RunRequest[],
    message: (accepted: RunRequest[]) => string
  ) => {
    setPendingKeys((keys) => [...keys, key]);
    const results = await Promise.allSettled(
      requests.map((request) => mutateAsync({ proposedChangeId, ...request }))
    );
    setPendingKeys((keys) => keys.filter((k) => k !== key));
    const accepted = requests.filter((_, i) => results[i]?.status === "fulfilled");
    if (accepted.length > 0) {
      toastStarted(message(accepted), proposedChangeId);
      onRunRequested(key.startsWith("check:"));
    }
    return accepted;
  };

  const reasonFor = (key: string, reason?: string) =>
    blocked ?? (pendingKeys.includes(key) ? SENDING : reason);

  const isBusy = (v: ValidatorItem) => isValidatorRunning(v) || tracker.isStarting(v.id);
  const canRetryNow = (v: ValidatorItem) => canRetry(v) && !tracker.isStarting(v.id);

  /**
   * An artifact definition retries only its failed artifacts, one request per definition, so a definition that is
   * still running is left out; any other check type can only run as a whole, once per type.
   */
  const retry = async (scope: ValidatorItem[], key: string, what: string) => {
    const ready = scope.filter(canRetryNow);
    const artifacts = ready.filter(isArtifactValidator);
    const kinds: ValidatorKind[] = ready
      .filter((v) => !isArtifactValidator(v))
      .map((v) => v.__typename);
    const isRetriedBy = (accepted: RunRequest[]) => (v: ValidatorItem) =>
      accepted.some((r) =>
        r.validatorId
          ? r.validatorId === v.id
          : checkTypesRunBy(r.checkType).includes(CHECK_TYPES[v.__typename])
      );
    const accepted = await send(
      key,
      [
        ...artifacts.map((v) => ({
          checkType: CHECK_TYPES[v.__typename],
          validatorId: v.id,
          retryFailedOnly: true,
        })),
        ...checkTypesToRun(kinds).map((checkType) => ({ checkType })),
      ],
      (accepted) =>
        `Retrying ${plural(
          sumOf(ready.filter(isRetriedBy(accepted)), (v) => v.failed_checks.count),
          "failed check",
          "failed checks"
        )} ${what}.`
    );
    tracker.track(
      validators
        .filter((v) => canRetryNow(v) && isRetriedBy(accepted)(v))
        .map((v) => ({
          validatorId: v.id,
          checkCount: v.failed_checks.count,
          failedOnly: isArtifactValidator(v),
        }))
    );
  };

  /** Records every validator a whole-run request starts, so each one shows as starting until it runs. */
  const trackRuns = (accepted: RunRequest[]) => {
    const types = accepted.flatMap((r) => checkTypesRunBy(r.checkType));
    tracker.track(
      validators
        .filter((v) => types.includes("ALL") || types.includes(CHECK_TYPES[v.__typename]))
        .map((v) => ({ validatorId: v.id, checkCount: 0, failedOnly: false }))
    );
  };

  const runKinds = async (kinds: ValidatorKind[], key: string, message: string) =>
    trackRuns(
      await send(
        key,
        checkTypesToRun(kinds).map((checkType) => ({ checkType })),
        () => message
      )
    );

  const retryable = validators.filter(canRetryNow);
  const retryLabel = (failed: number) =>
    failed > 0 ? `Retry ${formatCount(failed)} failed` : "Retry failed";

  const summary = {
    retryableCount: sumOf(retryable, (v) => v.failed_checks.count),
    retryReason: reasonFor(
      "summary:retry",
      retryable.length === 0
        ? tracker.retries.length > 0
          ? "Wait for the retry to finish"
          : WAIT_FOR_RUN
        : undefined
    ),
    runAllReason: reasonFor("summary:run"),
    isRetryPending: pendingKeys.includes("summary:retry"),
    isRunAllPending: pendingKeys.includes("summary:run"),
    retry: () => retry(validators, "summary:retry", "of this proposed change"),
    runAll: async () =>
      trackRuns(
        await send("summary:run", [{ checkType: "ALL" }], () => "Running all checks again.")
      ),
  };

  const validatorActions = (v: ValidatorItem): ScopeAction[] => {
    const failed = failedCountOf(v);
    const running = isBusy(v) ? WAIT_FOR_RUN : undefined;
    const runKey = `validator:${v.id}:run`;
    const retryKey = `validator:${v.id}:retry`;
    const artifact = isArtifactValidator(v);
    const description = RUN_KIND_DESCRIPTIONS[v.__typename];
    return [
      {
        key: "run",
        label: "Run all",
        description: artifact
          ? "Renders again the artifacts of this definition that this branch changes, including those that passed"
          : description,
        reason: reasonFor(runKey, running),
        onPress: artifact
          ? () => setConfirmRunAll(v)
          : () => runKinds([v.__typename], runKey, `Running all ${nameOf(v)} checks again.`),
      },
      {
        key: "retry",
        label: retryLabel(failed),
        description: artifact ? RENDERS_FAILED : description,
        reason: reasonFor(retryKey, running ?? (failed === 0 ? NOTHING_FAILED : undefined)),
        onPress: () => retry([v], retryKey, `of ${nameOf(v)}`),
      },
    ];
  };

  const categoryActions = (category: Category, scope: ValidatorItem[]): ScopeAction[] => {
    const failed = sumOf(scope, failedCountOf);
    const runKey = `category:${category.id}:run`;
    const retryKey = `category:${category.id}:retry`;
    const label = category.label.toLowerCase();
    const isArtifacts = category.id === "artifacts";
    return [
      {
        key: "run",
        label: "Run all",
        description: CATEGORY_RUN_DESCRIPTIONS[category.id] ?? `Runs all ${label} again`,
        reason: reasonFor(runKey),
        onPress: () => runKinds(category.kinds, runKey, `Running all ${label} again.`),
      },
      {
        key: "retry",
        label: retryLabel(failed),
        description:
          failed === 0
            ? undefined
            : isArtifacts
              ? RENDERS_FAILED
              : "Runs again each check type that has a failure; user-defined and repository checks run together",
        reason: reasonFor(
          retryKey,
          scope.some(canRetryNow)
            ? undefined
            : failed === 0 && !scope.some(isBusy)
              ? NOTHING_FAILED
              : WAIT_FOR_RUN
        ),
        onPress: () => retry(scope, retryKey, `in ${label}`),
      },
    ];
  };

  /** A failed artifact retries alone, and a passed one renders again while this branch still changes it. */
  const checkAction = (v: ValidatorItem, check: CheckItem): ScopeAction | undefined => {
    if (!isArtifactValidator(v)) return;
    const key = `check:${check.id}`;
    const reason = reasonFor(key, isBusy(v) ? WAIT_FOR_RUN : undefined);
    const target = targetOf(check);
    if (isUnresolved(check)) {
      return {
        key: "retry",
        label: "Retry",
        reason,
        onPress: async () => {
          const accepted = await send(
            key,
            [
              {
                checkType: "ARTIFACT",
                validatorId: v.id,
                checkIds: [check.id],
                retryFailedOnly: true,
              },
            ],
            () => `Retrying ${target}.`
          );
          if (accepted.length > 0) {
            tracker.track([
              { validatorId: v.id, checkCount: 1, checkIds: [check.id], failedOnly: true },
            ]);
          }
        },
      };
    }
    return {
      key: "run",
      label: "Run again",
      reason,
      onPress: async () => {
        const accepted = await send(
          key,
          [{ checkType: "ARTIFACT", validatorId: v.id, checkIds: [check.id] }],
          () => `Rendering ${target} again.`
        );
        if (accepted.length > 0) {
          tracker.track([
            { validatorId: v.id, checkCount: 0, checkIds: [check.id], failedOnly: false },
          ]);
        }
      },
    };
  };

  const confirmKey = confirmRunAll ? `validator:${confirmRunAll.id}:run` : "";
  const confirm = {
    validator: confirmRunAll,
    isPending: !!confirmRunAll && pendingKeys.includes(confirmKey),
    close: () => setConfirmRunAll(undefined),
    run: async () => {
      if (!confirmRunAll) return;
      const accepted = await send(
        confirmKey,
        [{ checkType: "ARTIFACT", validatorId: confirmRunAll.id }],
        () => `Rendering the artifacts of ${nameOf(confirmRunAll)} again.`
      );
      if (accepted.length === 0) return;
      tracker.track([{ validatorId: confirmRunAll.id, checkCount: 0, failedOnly: false }]);
      setConfirmRunAll(undefined);
    },
  };

  return {
    tracker,
    blocked,
    summary,
    validatorActions,
    categoryActions,
    checkAction,
    confirm,
    // A request still being sent counts as started, so the screen changes on the press itself.
    isRequestPending: pendingKeys.length > 0,
    isStarting: (v: ValidatorItem) =>
      tracker.isStarting(v.id) || pendingKeys.some((k) => k.startsWith(`validator:${v.id}:`)),
    isCheckQueued: (v: ValidatorItem, check: CheckItem) =>
      tracker.isQueued(v.id, check.id, isUnresolved(check)) ||
      pendingKeys.includes(`check:${check.id}`) ||
      pendingKeys.includes(`validator:${v.id}:run`) ||
      (pendingKeys.includes(`validator:${v.id}:retry`) && isUnresolved(check)),
  };
}
