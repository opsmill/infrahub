import { useState } from "react";
import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Link } from "@/shared/components/ui/link";

import { isValidatorRunning } from "@/entities/diff/domain/model/check";
import type { RunCheckParams } from "@/entities/diff/domain/use-cases/run-check";
import { useRunCheckMutation } from "@/entities/diff/ui/queries/run-check.mutation";
import { getProposedChangeDetailsUrl } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";

import type { ScopeAction } from "./checks-actions";
import {
  type Category,
  CHECK_TYPES,
  type CheckItem,
  canRetry,
  checkCountOf,
  failedCountOf,
  formatCount,
  isArtifactValidator,
  isUnresolved,
  nameOf,
  plural,
  RUN_KIND_DESCRIPTIONS,
  sumOf,
  type ValidatorItem,
  type ValidatorKind,
} from "./checks-model";
import { useRetryTracker } from "./use-retry-tracker";

export const SIGNED_OUT = "Sign in to run checks";
/** The backend refuses a run of a definition while its previous run has not finished. */
export const RUNNING = "Wait for the current run to finish";
const NOTHING_FAILED = "Nothing failed";
const SENDING = "Sending the request…";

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
  refetchValidators,
}: {
  proposedChangeId: string;
  validators: ValidatorItem[];
  isAuthenticated: boolean;
  refetchValidators: () => unknown;
}) {
  const tracker = useRetryTracker(validators, refetchValidators);
  const { mutateAsync } = useRunCheckMutation();
  const [pendingKey, setPendingKey] = useState<string>();
  const [confirmRunAll, setConfirmRunAll] = useState<ValidatorItem>();
  const signedOut = isAuthenticated ? undefined : SIGNED_OUT;

  const send = async (key: string, requests: RunRequest[], message: string) => {
    setPendingKey(key);
    try {
      await Promise.all(requests.map((request) => mutateAsync({ proposedChangeId, ...request })));
      toastStarted(message, proposedChangeId);
      return true;
    } catch {
      // The GraphQL client already shows the backend's message in an error toast.
      return false;
    } finally {
      setPendingKey(undefined);
    }
  };

  const reasonFor = (key: string, reason?: string) =>
    signedOut ?? (pendingKey === key ? SENDING : reason);

  /**
   * An artifact definition retries only its failed artifacts, one request per definition; any other check type can
   * only run as a whole, once per type.
   */
  const retry = async (scope: ValidatorItem[], key: string, what: string) => {
    const ready = scope.filter(canRetry);
    const artifacts = ready.filter(isArtifactValidator);
    const kinds: ValidatorKind[] = [
      ...new Set(ready.filter((v) => !isArtifactValidator(v)).map((v) => v.__typename)),
    ];
    const sent = await send(
      key,
      [
        ...artifacts.map((v) => ({
          checkType: CHECK_TYPES[v.__typename],
          validatorId: v.id,
          retryFailedOnly: true,
        })),
        ...kinds.map((kind) => ({ checkType: CHECK_TYPES[kind] })),
      ],
      `Retrying ${plural(
        sumOf(ready, (v) => v.failed_checks.count),
        "failed check",
        "failed checks"
      )} ${what}.`
    );
    if (!sent) return;
    tracker.track(
      [...artifacts, ...validators.filter((v) => kinds.includes(v.__typename) && canRetry(v))].map(
        (v) => ({ validatorId: v.id, checkCount: v.failed_checks.count })
      )
    );
  };

  const runKinds = (kinds: ValidatorKind[], key: string, message: string) =>
    send(
      key,
      kinds.map((kind) => ({ checkType: CHECK_TYPES[kind] })),
      message
    );

  const retryable = validators.filter(canRetry);

  const summary = {
    retryableCount: sumOf(retryable, (v) => v.failed_checks.count),
    retryReason: reasonFor(
      "summary:retry",
      retryable.length === 0
        ? tracker.retries.length > 0
          ? "Wait for the retry to finish"
          : RUNNING
        : undefined
    ),
    runAllReason: reasonFor("summary:run"),
    isRetryPending: pendingKey === "summary:retry",
    isRunAllPending: pendingKey === "summary:run",
    retry: () => retry(validators, "summary:retry", "of this proposed change"),
    runAll: () => send("summary:run", [{ checkType: "ALL" }], "Running all checks again."),
  };

  /** "Run all" first, as in the summary; "Retry failed" stays in the menu, disabled, when nothing failed. */
  const validatorActions = (v: ValidatorItem): ScopeAction[] => {
    const failed = failedCountOf(v);
    const running = isValidatorRunning(v) ? RUNNING : undefined;
    const runKey = `validator:${v.id}:run`;
    const retryKey = `validator:${v.id}:retry`;
    const retryLabel = failed > 0 ? `Retry ${formatCount(failed)} failed` : "Retry failed";
    const retryReason = reasonFor(retryKey, failed === 0 ? NOTHING_FAILED : running);
    if (!isArtifactValidator(v)) {
      const description = RUN_KIND_DESCRIPTIONS[v.__typename];
      return [
        {
          key: "run",
          label: "Run all",
          description,
          reason: reasonFor(runKey, running),
          onPress: () => runKinds([v.__typename], runKey, `Running all ${nameOf(v)} checks again.`),
        },
        {
          key: "retry",
          label: retryLabel,
          description,
          reason: retryReason,
          onPress: () => retry([v], retryKey, `of ${nameOf(v)}`),
        },
      ];
    }
    return [
      {
        key: "run",
        label: "Run all",
        description: `Renders the ${plural(checkCountOf(v), "artifact", "artifacts")} that this branch changes again, including those that passed`,
        reason: reasonFor(runKey, running),
        onPress: () => setConfirmRunAll(v),
      },
      {
        key: "retry",
        label: retryLabel,
        description: "Renders only the failed artifacts again",
        reason: retryReason,
        onPress: () => retry([v], retryKey, `of ${nameOf(v)}`),
      },
    ];
  };

  const categoryActions = (category: Category, scope: ValidatorItem[]): ScopeAction[] => {
    const failed = sumOf(scope, failedCountOf);
    const runKey = `category:${category.id}:run`;
    const retryKey = `category:${category.id}:retry`;
    const label = category.label.toLowerCase();
    return [
      {
        key: "run",
        label: "Run all",
        description:
          category.id === "artifacts"
            ? RUN_KIND_DESCRIPTIONS.CoreArtifactValidator
            : `Runs all ${label} again`,
        reason: reasonFor(runKey),
        onPress: () => runKinds(category.kinds, runKey, `Running all ${label} again.`),
      },
      {
        key: "retry",
        label: failed > 0 ? `Retry ${formatCount(failed)} failed` : "Retry failed",
        description:
          failed === 0
            ? undefined
            : category.id === "artifacts"
              ? "Renders only the failed artifacts again"
              : "Runs again each check type that has a failure",
        reason: reasonFor(
          retryKey,
          failed === 0 ? NOTHING_FAILED : scope.some(canRetry) ? undefined : RUNNING
        ),
        onPress: () => retry(scope, retryKey, `in ${label}`),
      },
    ];
  };

  /** Only artifact checks can run one by one. */
  const checkAction = (v: ValidatorItem, check: CheckItem): ScopeAction | undefined => {
    if (!isArtifactValidator(v)) return;
    const key = `check:${check.id}`;
    const reason = reasonFor(key, isValidatorRunning(v) ? RUNNING : undefined);
    const target = check.name?.value ?? check.display_label ?? check.id;
    if (isUnresolved(check)) {
      return {
        key: "retry",
        label: "Retry",
        reason,
        onPress: async () => {
          const sent = await send(
            key,
            [
              {
                checkType: "ARTIFACT",
                validatorId: v.id,
                checkIds: [check.id],
                retryFailedOnly: true,
              },
            ],
            `Retrying ${target}.`
          );
          if (sent) tracker.track([{ validatorId: v.id, checkCount: 1 }]);
        },
      };
    }
    return {
      key: "run",
      label: "Run again",
      reason,
      onPress: () =>
        send(
          key,
          [{ checkType: "ARTIFACT", validatorId: v.id, checkIds: [check.id] }],
          `Rendering ${target} again.`
        ),
    };
  };

  const confirmKey = confirmRunAll ? `validator:${confirmRunAll.id}:run` : "";
  const confirm = {
    validator: confirmRunAll,
    isPending: !!confirmRunAll && pendingKey === confirmKey,
    close: () => setConfirmRunAll(undefined),
    run: async () => {
      if (!confirmRunAll) return;
      const sent = await send(
        confirmKey,
        [{ checkType: "ARTIFACT", validatorId: confirmRunAll.id }],
        `Rendering the artifacts of ${nameOf(confirmRunAll)} again.`
      );
      if (sent) setConfirmRunAll(undefined);
    },
  };

  return { tracker, signedOut, summary, validatorActions, categoryActions, checkAction, confirm };
}
