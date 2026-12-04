import React from "react";
import { toast } from "react-toastify";
import { sumBy } from "remeda";

import type { CheckType } from "@/shared/api/graphql/generated/types";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Link } from "@/shared/components/ui/link";
import { formatNumberDisplay } from "@/shared/utils/number";

import { type Category, CHECK_TYPES, type ValidatorKind } from "@/entities/diff/domain/model/check";
import {
  canRetry,
  checkTypesRunBy,
  checkTypesToRun,
  failedCountOf,
  hasFailedToRun,
  isArtifactValidator,
  isKnownKind,
  isUnresolved,
  isValidatorRunning,
} from "@/entities/diff/domain/rules/check";
import type { CheckItem } from "@/entities/diff/domain/use-cases/get-validator-details";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";
import type { RunCheckParams } from "@/entities/diff/domain/use-cases/run-check";
import { useRunCheckMutation } from "@/entities/diff/ui/queries/run-check.mutation";
import { getProposedChangeDetailsUrl } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";

import type { ScopeAction } from "./checks-actions";
import { nameOf, plural, RUN_KIND_DESCRIPTIONS, targetOf } from "./checks-text";
import { type RunScope, useRunTracker } from "./use-run-tracker";

const SIGNED_OUT = "Sign in to run checks";
const NOT_OPEN = "Only an open proposed change can run checks";
/** A failed-only retry of a definition whose previous run has not finished is refused by the backend. */
const WAIT_FOR_RUN = "Wait for the current run to finish";
const NOTHING_FAILED = "Nothing failed";
const NO_FAILED_CHECK = "It recorded no failed check to retry; use Run all";
const UNSUPPORTED = "This page cannot run this check type on its own";
const SENDING = "Sending the request…";
const RENDERS_FAILED = "Renders only the failed artifacts again";
const CATEGORY_RUN_DESCRIPTIONS: Record<string, string> = {
  artifacts: RUN_KIND_DESCRIPTIONS.CoreArtifactValidator,
  user: RUN_KIND_DESCRIPTIONS.CoreUserValidator,
  system: "Runs all system checks and user-defined checks again",
};

/** One mutation and the run it requests. */
type RunEntry = { request: Omit<RunCheckParams, "proposedChangeId">; scope: RunScope };

const runOfType = (checkType: CheckType, checkCount = 0): RunEntry => ({
  request: { checkType },
  scope: { checkTypes: checkTypesRunBy(checkType), checkCount, failedOnly: false },
});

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
  const tracker = useRunTracker(validators);
  const { mutateAsync } = useRunCheckMutation();
  const [pendingKeys, setPendingKeys] = React.useState<string[]>([]);
  const [confirmRunAll, setConfirmRunAll] = React.useState<ValidatorItem>();
  const blocked = isAuthenticated ? (isProposedChangeOpen ? undefined : NOT_OPEN) : SIGNED_OUT;

  /** Tracks the runs from the press, so the screen changes at once, and returns the entries the backend accepted. */
  const send = async ({
    key,
    entries,
    fromCard = false,
    message,
  }: {
    key: string;
    entries: RunEntry[];
    fromCard?: boolean;
    message: (accepted: RunEntry[]) => string;
  }) => {
    const ids = tracker.track(entries.map((entry) => entry.scope));
    setPendingKeys((keys) => [...keys, key]);
    const results = await Promise.allSettled(
      entries.map(({ request }) => mutateAsync({ proposedChangeId, ...request }))
    );
    setPendingKeys((keys) => keys.filter((k) => k !== key));
    tracker.forget(ids.filter((_, i) => results[i]?.status !== "fulfilled"));
    const accepted = entries.filter((_, i) => results[i]?.status === "fulfilled");
    if (accepted.length > 0) {
      toastStarted(message(accepted), proposedChangeId);
      onRunRequested(fromCard);
    }
    return accepted;
  };

  const reasonFor = (key: string, reason?: string) =>
    blocked ?? (pendingKeys.includes(key) ? SENDING : reason);

  const isBusy = (v: ValidatorItem) => isValidatorRunning(v) || tracker.isAwaited(v);
  const canRetryNow = (v: ValidatorItem) =>
    isKnownKind(v.__typename) && canRetry(v) && !tracker.isAwaited(v);
  const retryableCountOf = (scope: ValidatorItem[]) =>
    sumBy(scope.filter(canRetryNow), (v) => v.failed_checks.count);

  /**
   * An artifact definition retries only its failed artifacts, one request per definition, so a definition that is
   * still running is left out; any other check type can only run as a whole, once per type.
   */
  const retry = (scope: ValidatorItem[], key: string, what: string) => {
    const ready = scope.filter(canRetryNow);
    const others = ready.filter((v) => !isArtifactValidator(v));
    const failedOfTypes = (types: CheckType[]) =>
      sumBy(
        others.filter((v) => types.includes(CHECK_TYPES[v.__typename])),
        (v) => v.failed_checks.count
      );
    return send({
      key,
      entries: [
        ...ready.filter(isArtifactValidator).map((v) => ({
          request: {
            checkType: CHECK_TYPES[v.__typename],
            validatorId: v.id,
            retryFailedOnly: true,
          },
          scope: { validatorId: v.id, checkCount: v.failed_checks.count, failedOnly: true },
        })),
        ...checkTypesToRun(others.map((v) => v.__typename)).map((checkType) =>
          runOfType(checkType, failedOfTypes(checkTypesRunBy(checkType)))
        ),
      ],
      message: (accepted) =>
        `Retrying ${plural(
          sumBy(accepted, (entry) => entry.scope.checkCount),
          "failed check",
          "failed checks"
        )} ${what}.`,
    });
  };

  const nothingToRetryReason = (scope: ValidatorItem[], failed: number) => {
    if (scope.some(isBusy)) return;
    // With no run in progress, a failure that cannot retry is of a type this page cannot run.
    if (failed > 0) return UNSUPPORTED;
    return scope.some(hasFailedToRun) ? NO_FAILED_CHECK : NOTHING_FAILED;
  };

  /** A request of user-defined or repository checks runs both types, so either running makes the other busy. */
  const isRunBy = (kinds: ValidatorKind[]) => {
    const types = checkTypesToRun(kinds).flatMap(checkTypesRunBy);
    return (v: ValidatorItem) => types.includes(CHECK_TYPES[v.__typename]) && isBusy(v);
  };

  const retryLabel = (failed: number) =>
    failed > 0 ? `Retry ${formatNumberDisplay(failed)} failed` : "Retry failed";

  const summary = {
    retryableCount: retryableCountOf(validators),
    retryLabel: retryLabel(retryableCountOf(validators) || sumBy(validators, failedCountOf)),
    retryReason: reasonFor(
      "summary:retry",
      validators.some(canRetryNow)
        ? undefined
        : (nothingToRetryReason(validators, sumBy(validators, failedCountOf)) ?? WAIT_FOR_RUN)
    ),
    runAllReason: reasonFor("summary:run"),
    isRetryPending: pendingKeys.includes("summary:retry"),
    isRunAllPending: pendingKeys.includes("summary:run"),
    retry: () => retry(validators, "summary:retry", "of this proposed change"),
    runAll: () =>
      send({
        key: "summary:run",
        entries: [runOfType("ALL")],
        message: () => "Running all checks again.",
      }),
  };

  const unavailableReasonOf = (v: ValidatorItem) => {
    if (!isKnownKind(v.__typename)) return UNSUPPORTED;
    return isBusy(v) ? WAIT_FOR_RUN : undefined;
  };

  const validatorActions = (v: ValidatorItem): ScopeAction[] => {
    const failed = failedCountOf(v);
    const unavailable = unavailableReasonOf(v);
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
        reason: reasonFor(runKey, unavailable),
        onPress: artifact
          ? () => setConfirmRunAll(v)
          : () =>
              send({
                key: runKey,
                entries: checkTypesToRun([v.__typename]).map((checkType) => runOfType(checkType)),
                message: () => `Running all ${nameOf(v)} checks again.`,
              }),
      },
      {
        key: "retry",
        label: retryLabel(failed),
        description: artifact ? RENDERS_FAILED : description,
        reason: reasonFor(
          retryKey,
          unavailable ??
            (failed === 0 ? (hasFailedToRun(v) ? NO_FAILED_CHECK : NOTHING_FAILED) : undefined)
        ),
        onPress: () => retry([v], retryKey, `of ${nameOf(v)}`),
      },
    ];
  };

  const categoryActions = (category: Category, scope: ValidatorItem[]): ScopeAction[] => {
    const failed = sumBy(scope, failedCountOf);
    const runKey = `category:${category.id}:run`;
    const retryKey = `category:${category.id}:retry`;
    const label = category.label.toLowerCase();
    const isArtifacts = category.id === "artifacts";
    return [
      {
        key: "run",
        label: "Run all",
        description: CATEGORY_RUN_DESCRIPTIONS[category.id] ?? `Runs all ${label} again`,
        reason: reasonFor(
          runKey,
          validators.some(isRunBy(category.kinds)) ? WAIT_FOR_RUN : undefined
        ),
        onPress: () =>
          send({
            key: runKey,
            entries: checkTypesToRun(category.kinds).map((checkType) => runOfType(checkType)),
            message: () => `Running all ${label} again.`,
          }),
      },
      {
        key: "retry",
        // The retry leaves out the failures of a definition that still runs, so the label does when any can retry.
        label: retryLabel(retryableCountOf(scope) || failed),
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
            : (nothingToRetryReason(scope, failed) ?? WAIT_FOR_RUN)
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
    const failedOnly = isUnresolved(check);
    const request: RunEntry["request"] = {
      checkType: "ARTIFACT",
      validatorId: v.id,
      checkIds: [check.id],
    };
    return {
      key: failedOnly ? "retry" : "run",
      label: failedOnly ? "Retry" : "Run again",
      reason,
      onPress: () =>
        send({
          key,
          fromCard: true,
          entries: [
            {
              request: failedOnly ? { ...request, retryFailedOnly: true } : request,
              scope: {
                validatorId: v.id,
                checkCount: failedOnly ? 1 : 0,
                checkIds: [check.id],
                failedOnly,
              },
            },
          ],
          message: () => (failedOnly ? `Retrying ${target}.` : `Rendering ${target} again.`),
        }),
    };
  };

  const confirmKey = confirmRunAll ? `validator:${confirmRunAll.id}:run` : "";
  const confirm = {
    validator: confirmRunAll,
    isPending: !!confirmRunAll && pendingKeys.includes(confirmKey),
    close: () => setConfirmRunAll(undefined),
    run: async () => {
      if (!confirmRunAll) return;
      const latest = validators.find((v) => v.id === confirmRunAll.id);
      // The definition can start running while the dialog is open, and a second run would reset it.
      if (!latest || isBusy(latest)) {
        setConfirmRunAll(undefined);
        toast(
          <Alert
            type={ALERT_TYPES.INFO}
            message={`${nameOf(confirmRunAll)} is running; wait for the run to finish.`}
          />
        );
        return;
      }
      const accepted = await send({
        key: confirmKey,
        entries: [
          {
            request: { checkType: "ARTIFACT", validatorId: confirmRunAll.id },
            scope: { validatorId: confirmRunAll.id, checkCount: 0, failedOnly: false },
          },
        ],
        message: () => `Rendering the artifacts of ${nameOf(confirmRunAll)} again.`,
      });
      if (accepted.length > 0) setConfirmRunAll(undefined);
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
    isStarting: (v: ValidatorItem) => tracker.isStarting(v.id),
    runStateOf: (v: ValidatorItem, check: CheckItem) =>
      tracker.runStateOf(v.id, check.id, isUnresolved(check)),
  };
}
