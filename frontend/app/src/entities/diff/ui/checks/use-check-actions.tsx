import React from "react";
import { toast } from "react-toastify";
import { sumBy } from "remeda";

import { BranchStatus, type CheckType } from "@/shared/api/graphql/generated/types";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Link } from "@/shared/components/ui/link";
import { formatNumberDisplay } from "@/shared/utils/number";

import { useBranchStatus } from "@/entities/branches/ui/hooks/use-branch-status";
import { type Category, CHECK_TYPES } from "@/entities/diff/domain/model/check";
import {
  canRetry,
  checkTypeOf,
  checkTypesToRun,
  failedCountOf,
  hasFailedToRun,
  isArtifactValidator,
  isKnownKind,
  isUnresolved,
  isUserValidator,
  isValidatorRunning,
  runsOnItsOwn,
} from "@/entities/diff/domain/rules/check";
import type { CheckItem } from "@/entities/diff/domain/use-cases/get-validator-details";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";
import type { RunCheckParams } from "@/entities/diff/domain/use-cases/run-check";
import { useRunCheckMutation } from "@/entities/diff/ui/queries/run-check.mutation";
import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";

import type { ScopeAction } from "./checks-actions";
import {
  artifactNameOf,
  hasRowRunText,
  NOT_REFRESHED,
  nameOf,
  plural,
  RUN_TEXTS,
  rowRunTextOf,
  runLabelOf,
  type StateTone,
  targetOf,
} from "./checks-text";
import { type RunScope, useRunTracker } from "./use-run-tracker";

const SIGNED_OUT = "Sign in to run checks";
const NOT_OPEN = "Only an open proposed change can run checks";
/** A failed-only retry of a definition whose previous run has not finished is refused by the backend. */
const WAIT_FOR_RUN = "Wait for the current run to finish";
const NOTHING_FAILED = "Nothing failed";
const NO_FAILED_CHECK = "It recorded no failed check to retry; use Run all";
const NO_FAILED_USER_CHECK = "It recorded no failed check to retry; use Run again";
const UNSUPPORTED = "This page cannot run this check type on its own";
const SENDING = "Sending the request…";
const RENDERS_FAILED = "Renders only the failed artifacts again";
const RETRIES_ARTIFACTS_ONLY = `${RENDERS_FAILED}. To run other checks again, use Run all.`;
const RERUNS_DEFINITION =
  "Runs again the members of this check definition that this branch selects, including those that passed. It removes no result";
const RUNS_FAILED = "Runs again only the members whose check failed or did not finish";

const NO_VALIDATORS: ValidatorItem[] = [];

/** One mutation and the run it requests. */
type RunEntry = { request: Omit<RunCheckParams, "proposedChangeId">; scope: RunScope };

const runOfType = (checkType: CheckType): RunEntry => ({
  request: { checkType },
  scope: { checkTypes: [checkType], checkCount: 0, failedOnly: false },
});

interface ProposedChangeTasksLinkProps {
  id: string;
}

function ProposedChangeTasksLink({ id }: ProposedChangeTasksLinkProps) {
  const urls = useProposedChangeUrls();
  return (
    <Link to={urls.details(id, "tasks")} className="underline">
      View the tasks
    </Link>
  );
}

function toastRunResult(message: string, proposedChangeId: string, failures: string[]) {
  const hasFailures = failures.length > 0;
  toast(
    <Alert
      type={hasFailures ? ALERT_TYPES.WARNING : ALERT_TYPES.INFO}
      message={
        <>
          {message && (
            <>
              {message} <ProposedChangeTasksLink id={proposedChangeId} />
            </>
          )}
          {hasFailures && <div>Could not start checks. {failures.join(" ")}</div>}
        </>
      }
    />
  );
}

export function useCheckActions({
  sourceBranch,
  proposedChangeId,
  validators: loaded,
  isAuthenticated,
  isProposedChangeOpen,
  isOutOfDate,
  onRunRequested,
}: {
  sourceBranch?: string;
  proposedChangeId: string;
  /** Undefined until the validators load. */
  validators: ValidatorItem[] | undefined;
  isAuthenticated: boolean;
  isProposedChangeOpen: boolean;
  /** The last refresh failed, so the actions would be chosen from results that can be out of date. */
  isOutOfDate: boolean;
  /** Called when the backend accepted at least one request; `fromCard` is true for the action of one check. */
  onRunRequested: (fromCard: boolean) => void;
}) {
  const tracker = useRunTracker(proposedChangeId, loaded);
  const validators = loaded ?? NO_VALIDATORS;
  const { mutateAsync } = useRunCheckMutation(sourceBranch);
  const [pendingKeys, setPendingKeys] = React.useState<string[]>([]);
  const [confirmRunAll, setConfirmRunAll] = React.useState<ValidatorItem>();
  const sourceStatus = useBranchStatus(sourceBranch ?? "");
  const blocked = !isAuthenticated
    ? SIGNED_OUT
    : !isProposedChangeOpen
      ? NOT_OPEN
      : sourceStatus === BranchStatus.MERGE_FAILED
        ? "Recover the failed merge on the source branch before running checks."
        : undefined;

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
    tracker.forget(
      ids.filter(
        (_, i) => results[i]?.status !== "fulfilled" || entries[i]?.request.checkType === "SCHEMA"
      )
    );
    const accepted = entries.filter((_, i) => results[i]?.status === "fulfilled");
    const failures = results.flatMap((result, index) => {
      if (result.status === "fulfilled") return [];
      const request = entries[index]!.request;
      const validator = validators.find((v) => v.id === request.validatorId);
      const label = validator ? nameOf(validator) : request.checkType;
      const reason = result.reason instanceof Error ? result.reason.message : "Request failed.";
      return [`${label}: ${reason}`];
    });
    toastRunResult(accepted.length ? message(accepted) : "", proposedChangeId, failures);
    if (accepted.length > 0) onRunRequested(fromCard);
    return accepted;
  };

  const reasonFor = (key: string, reason?: string) =>
    blocked ?? (isOutOfDate ? NOT_REFRESHED : pendingKeys.includes(key) ? SENDING : reason);

  const isBusy = (v: ValidatorItem) => isValidatorRunning(v) || tracker.isAwaited(v);
  const canRetryNow = (v: ValidatorItem) => runsOnItsOwn(v) && canRetry(v) && !tracker.isAwaited(v);
  const retryableCountOf = (scope: ValidatorItem[]) =>
    sumBy(scope.filter(canRetryNow), (v) => v.failed_checks.count);

  /**
   * The backend retries only the failed checks of an artifact definition or of a user validator, one request per
   * validator, so a validator that is still running is left out.
   */
  const retry = (scope: ValidatorItem[], key: string, what: string) =>
    send({
      key,
      entries: scope.filter(canRetryNow).map((v) => ({
        request: { checkType: checkTypeOf(v), validatorId: v.id, retryFailedOnly: true },
        scope: { validatorId: v.id, checkCount: v.failed_checks.count, failedOnly: true },
      })),
      message: (accepted) =>
        `Retrying ${plural(
          sumBy(accepted, (entry) => entry.scope.checkCount),
          "failed check",
          "failed checks"
        )} ${what}.`,
    });

  /** The reason a retry of these artifact definitions is unavailable, if it is. */
  const retryReasonOf = (definitions: ValidatorItem[]) => {
    if (definitions.some(canRetryNow)) return;
    if (definitions.some(isBusy)) return WAIT_FOR_RUN;
    return definitions.some(hasFailedToRun) ? NO_FAILED_CHECK : NOTHING_FAILED;
  };

  const isRunBy = (checkTypes: CheckType[]) => (v: ValidatorItem) =>
    checkTypes.includes(checkTypeOf(v)) && isBusy(v);

  const retryLabel = (failed: number) =>
    failed > 0 ? `Retry ${formatNumberDisplay(failed)} failed` : "Retry failed";
  // The retry leaves out the failures of a definition that still runs, so the label does when any can retry.
  const retryLabelOf = (definitions: ValidatorItem[]) =>
    retryLabel(retryableCountOf(definitions) || sumBy(definitions, failedCountOf));

  const definitions = validators.filter(isArtifactValidator);
  const failedArtifactCount = sumBy(definitions, failedCountOf);
  const summary = {
    failedArtifactCount,
    retryableCount: retryableCountOf(definitions),
    retryLabel: retryLabelOf(definitions),
    retryDescription: RETRIES_ARTIFACTS_ONLY,
    retryReason: reasonFor("summary:retry", retryReasonOf(definitions)),
    runAllReason: reasonFor("summary:run"),
    isRetryPending: pendingKeys.includes("summary:retry"),
    isRunAllPending: pendingKeys.includes("summary:run"),
    retry: () => retry(definitions, "summary:retry", "of this proposed change"),
    runAll: () =>
      send({
        key: "summary:run",
        entries: [runOfType("ALL")],
        message: () => "Running all checks again.",
      }),
  };

  /**
   * The run of an artifact definition waits only for that definition, while the run of another validator covers every
   * validator of its check type, so it waits for all of them. The retry and the run again of a user validator are
   * scoped to it and wait only for that validator.
   */
  const unavailableReasonOf = (v: ValidatorItem) => {
    if (!isKnownKind(v.__typename)) return UNSUPPORTED;
    const isWaiting = isArtifactValidator(v)
      ? isBusy(v)
      : validators.some(isRunBy([checkTypeOf(v)]));
    return isWaiting ? WAIT_FOR_RUN : undefined;
  };

  const retryActionOf = (
    v: ValidatorItem,
    {
      description,
      unavailable,
      noFailedCheck = NO_FAILED_CHECK,
    }: { description: string; unavailable?: string; noFailedCheck?: string }
  ): ScopeAction => {
    const failed = failedCountOf(v);
    const retryKey = `validator:${v.id}:retry`;
    return {
      key: "retry",
      label: retryLabel(failed),
      description,
      reason: reasonFor(
        retryKey,
        unavailable ??
          (failed === 0 ? (hasFailedToRun(v) ? noFailedCheck : NOTHING_FAILED) : undefined)
      ),
      onPress: () => retry([v], retryKey, `of ${nameOf(v)}`),
    };
  };

  const validatorActions = (v: ValidatorItem): ScopeAction[] => {
    const unavailable = unavailableReasonOf(v);
    const runKey = `validator:${v.id}:run`;
    // The backend retries only the failed checks of an artifact definition or of a user validator.
    if (!isArtifactValidator(v)) {
      const text = rowRunTextOf(v);
      const runAll: ScopeAction = {
        key: "run",
        label: runLabelOf(v),
        description: text?.description,
        reason: reasonFor(runKey, unavailable),
        onPress: () =>
          text &&
          send({
            key: runKey,
            entries: [runOfType(checkTypeOf(v))],
            message: () => text.notification,
          }),
      };
      if (!isUserValidator(v)) return [runAll];
      // A user validator also runs on its own, and only this validator has to be idle for that.
      const ownUnavailable = isBusy(v) ? WAIT_FOR_RUN : undefined;
      const rerunKey = `validator:${v.id}:rerun`;
      return [
        runAll,
        {
          key: "rerun",
          label: "Run again",
          description: RERUNS_DEFINITION,
          reason: reasonFor(rerunKey, ownUnavailable),
          onPress: () =>
            send({
              key: rerunKey,
              entries: [
                {
                  request: { checkType: "USER", validatorId: v.id },
                  scope: { validatorId: v.id, checkCount: 0, failedOnly: false },
                },
              ],
              message: () => `Running ${nameOf(v)} again.`,
            }),
        },
        retryActionOf(v, {
          description: RUNS_FAILED,
          unavailable: ownUnavailable,
          noFailedCheck: NO_FAILED_USER_CHECK,
        }),
      ];
    }
    return [
      {
        key: "run",
        label: runLabelOf(v),
        description:
          "Renders again the artifacts of this definition that this branch changes, including those that passed",
        reason: reasonFor(runKey, unavailable),
        onPress: () => setConfirmRunAll(v),
      },
      retryActionOf(v, { description: RENDERS_FAILED, unavailable }),
    ];
  };

  const categoryActions = (
    category: Category,
    scope: ValidatorItem[],
    schemaTone?: StateTone
  ): ScopeAction[] => {
    const runKey = `category:${category.id}:run`;
    const retryKey = `category:${category.id}:retry`;
    const text = RUN_TEXTS[`group:${category.id}`];
    // The repository tests share their validator type with the repository checks but run with their own check type.
    const checkTypes = checkTypesToRun([
      ...category.kinds.map((kind) => CHECK_TYPES[kind]),
      ...scope.filter((v) => isKnownKind(v.__typename)).map(checkTypeOf),
    ]);
    const includeSchema = category.id === "system" && !!schemaTone;
    if (includeSchema) checkTypes.push("SCHEMA");
    const run: ScopeAction = {
      key: "run",
      label: text.label,
      description: text.description,
      reason: reasonFor(
        runKey,
        (includeSchema && schemaTone === "running") || validators.some(isRunBy(checkTypes))
          ? WAIT_FOR_RUN
          : undefined
      ),
      onPress: () =>
        send({
          key: runKey,
          entries: checkTypes.map((checkType) => runOfType(checkType)),
          message: (accepted) =>
            accepted.length === checkTypes.length
              ? text.notification
              : accepted
                  .map(({ request: { checkType } }) =>
                    checkType === "SCHEMA"
                      ? "Running the pre-merge schema checks again."
                      : hasRowRunText(checkType)
                        ? RUN_TEXTS[checkType].notification
                        : text.notification
                  )
                  .join(" "),
        }),
    };
    const definitions = scope.filter(isArtifactValidator);
    if (definitions.length === 0) return [run];
    return [
      run,
      {
        key: "retry",
        label: retryLabelOf(definitions),
        description: RENDERS_FAILED,
        reason: reasonFor(retryKey, retryReasonOf(definitions)),
        onPress: () => retry(definitions, retryKey, `in ${category.label.toLowerCase()}`),
      },
    ];
  };

  /**
   * A failed check retries alone, and a passed artifact renders again while this branch still changes it, as a
   * passed user check runs again.
   */
  const checkAction = (v: ValidatorItem, check: CheckItem): ScopeAction | undefined => {
    if (!runsOnItsOwn(v)) return;
    const key = `check:${check.id}`;
    const reason = reasonFor(key, isBusy(v) ? WAIT_FOR_RUN : undefined);
    const target = targetOf(check, artifactNameOf(v));
    const failedOnly = isUnresolved(check);
    const request: RunEntry["request"] = {
      checkType: checkTypeOf(v),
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
          message: () =>
            failedOnly
              ? `Retrying ${target}.`
              : `${isArtifactValidator(v) ? "Rendering" : "Running"} ${target} again.`,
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
