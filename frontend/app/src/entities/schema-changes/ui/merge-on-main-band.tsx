import { Spinner, Tooltip } from "@infrahub/ui";
import type React from "react";
import { Button as AriaButton } from "react-aria-components";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { RetryNotice } from "@/shared/components/errors/retry-notice";
import { useFormatDate } from "@/shared/context/date-preferences-context";

import type { BeforeMergeResult } from "@/entities/schema-changes/domain/model/before-merge-result";
import {
  getMainChangesOnBranch,
  getMergeCheckState,
  getMergeStops,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { isImpactPending } from "@/entities/schema-changes/domain/rules/impact-calculation";
import { isCheckedAfterAttempt } from "@/entities/schema-changes/domain/rules/merge-application";
import { getMergeAttemptEnding } from "@/entities/schema-changes/ui/attempt.view";
import { CheckMergeButton } from "@/entities/schema-changes/ui/check-merge-button";
import { DataValidationsOnMain } from "@/entities/schema-changes/ui/data-validations-on-main";
import { Explanation } from "@/entities/schema-changes/ui/explanation";
import { CalculationTaskLink } from "@/entities/schema-changes/ui/impact-calculation";
import { BandMergeAttempt } from "@/entities/schema-changes/ui/merge-attempt";
import { OutOfDateText } from "@/entities/schema-changes/ui/out-of-date-text";
import { useGetMergeApplication } from "@/entities/schema-changes/ui/queries/get-merge-application.query";
import { useGetStagedSchemaChange } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import {
  getCheckNotStartedReason,
  getMergeCheckTitle,
  getMergeDataNotice,
  MERGE_CHECK_LOOK,
  OUT_OF_DATE_LOOK,
} from "@/entities/schema-changes/ui/result-on-main.view";
import { useBranchReference } from "@/entities/schema-changes/ui/schema-change-history";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";

import { useStartMergeCheck } from "./hooks/use-start-merge-check";
import { getMergeBlockers } from "./merge-blockers";
import { type MergeNotice, MergeOverview, MergeVerdict } from "./merge-overview";
import { MergeStopsLine } from "./merge-stops-line";
import { useMergeCheck } from "./result-on-main";

function MergeCheckTime({ result }: { result: BeforeMergeResult }) {
  const { formatDate } = useFormatDate();
  const notice = getMergeDataNotice(result);
  const label =
    result.status === SchemaChangeImpactStatus.WAITING
      ? "Requested"
      : isImpactPending(result.status)
        ? "Started"
        : "Checked";
  const timestamp = (
    <time dateTime={result.calculated_at} className="text-xs tabular-nums">
      {label} {formatDate(new Date(result.calculated_at), "datetime")}
    </time>
  );
  if (!notice) return <span className="text-foreground-muted">{timestamp}</span>;
  return (
    <Tooltip message={notice}>
      <AriaButton className="inline-flex cursor-help items-center gap-1 rounded-md bg-warning-surface px-2 py-1 text-warning">
        <Icon icon={OUT_OF_DATE_LOOK.icon} aria-hidden="true" />
        {timestamp}
      </AriaButton>
    </Tooltip>
  );
}

interface MergeOnMainBandProps {
  rebaseAction: React.ReactNode;
  /** The branch whose merge into the default branch the band describes. */
  branchName: string;
}

/**
 * What merging the branch into the default branch would do, under the header of the view: the
 * verdict of the last check with why, its time and the button that checks again; the notices; the
 * operations of the merge by their outcome; and the two steps of the merge.
 */
export function MergeOnMainBand({ branchName, rebaseAction }: MergeOnMainBandProps) {
  const { merge, query } = useMergeCheck();
  const isOpen = merge.state === "OPEN";
  const {
    data: result,
    error,
    refetch,
    nextStepsError,
    nextDataValidationsError,
    isLoadingSteps,
    isLoadingValidations,
  } = query;
  const check = useStartMergeCheck(branchName, result);
  const mergeQuery = useGetMergeApplication({ branchName }, { enabled: isOpen });
  const stagedQuery = useGetStagedSchemaChange({ branchName }, { enabled: isOpen });
  const here = useBranchReference();

  if (merge.state === "NONE") return null;
  const main = merge.mainBranchName;

  const lastMerge = mergeQuery.data;
  const staged = stagedQuery.data;
  const attempt = isOpen && (
    <>
      {stagedQuery.error && (
        <SchemaChangeLoadFailed
          className="pt-1"
          message={`Could not load the staged schema of ${branchName}: ${stagedQuery.error.message}`}
          onRetry={stagedQuery.refetch}
        />
      )}
      {mergeQuery.error && (
        <SchemaChangeLoadFailed
          className="pt-1"
          message={`Could not load the last merge into ${main}: ${mergeQuery.error.message}`}
          onRetry={mergeQuery.refetch}
        />
      )}
      <BandMergeAttempt application={lastMerge} branchName={branchName} mainBranchName={main} />
    </>
  );
  if (merge.state === "CLOSED" || result === undefined) {
    let verdict: React.ReactNode;
    let label: string;
    if (merge.state === "CLOSED") {
      verdict = <span>{merge.reason}</span>;
      label = "Branch closed";
    } else if (error) {
      verdict = (
        <SchemaChangeLoadFailed
          message={`Could not load the check of the merge into ${main}: ${error.message}`}
          onRetry={refetch}
        />
      );
      label = "Could not load check";
    } else {
      verdict = (
        <div className="flex items-center gap-2">
          <Spinner aria-hidden="true" />
          Loading the check of the merge into {main}…
        </div>
      );
      label = "Loading check…";
    }
    return (
      <MergeOverview
        branchName={branchName}
        mainBranchName={main}
        here={here}
        checkStateLabel={label}
        verdict={verdict}
        notices={isOpen && staged ? getMergeBlockers(null, branchName, true) : undefined}
      >
        {attempt}
      </MergeOverview>
    );
  }

  const state = getMergeCheckState(result);
  const stops = getMergeStops(result);
  const isReadingVerdict =
    (state === "PASSES" && isOpen && stagedQuery.isPending) ||
    (state === "PARTLY_READ" &&
      (isLoadingSteps || isLoadingValidations) &&
      !nextStepsError &&
      !nextDataValidationsError);
  const displayState =
    staged && (state === "PASSES" || state === "NOT_CHECKED") ? "REFUSED" : state;
  const unconfirmed = displayState === "PASSES" && !!stagedQuery.error;
  const { icon, tone } = unconfirmed
    ? OUT_OF_DATE_LOOK
    : MERGE_CHECK_LOOK[isReadingVerdict ? "CHECKING" : displayState];
  const isChecking = state === "CHECKING";
  const isDone = result?.status === SchemaChangeImpactStatus.DONE;
  const mainSteps = result ? getMainChangesOnBranch(result).steps : [];
  const areStepsShown = isDone && mainSteps.length > 0;

  const reason = isChecking ? (
    result?.stage
  ) : stops.length > 0 ? (
    <MergeStopsLine
      stops={stops}
      branchName={branchName}
      mainBranchName={main}
      here={here}
      isUncheckedCounted={!areStepsShown}
    />
  ) : state === "CHECK_FAILED" && (result?.error || result?.task_id) ? (
    <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-1">
      {result.error && <span className="break-words">{result.error}</span>}
      <CalculationTaskLink calculation={result} />
    </span>
  ) : state === "NOT_CHECKED" ? (
    merge.canStartCheck && `Check the merge to see how these changes would affect ${main}.`
  ) : (
    displayState === "PASSES" &&
    lastMerge &&
    isCheckedAfterAttempt(result?.calculated_at, lastMerge) &&
    `Checked again after the last merge ${getMergeAttemptEnding(lastMerge.status)}.`
  );

  const blockers = getMergeBlockers(
    result,
    branchName,
    staged === undefined ? undefined : !!staged
  );
  const notices: MergeNotice[] = [
    ...blockers,
    ...(result?.out_of_date
      ? [
          {
            key: "out-of-date",
            tone: OUT_OF_DATE_LOOK.tone,
            icon: OUT_OF_DATE_LOOK.icon,
            text: <OutOfDateText here={here} mainBranchName={main} />,
          },
        ]
      : []),
    ...(check.isNotStarted
      ? [
          {
            key: "not-started",
            tone: "muted" as const,
            icon: "mdi:information-outline",
            role: "status" as const,
            text: (
              <>
                No new check started{" "}
                <Explanation label="Why no new check started">
                  {getCheckNotStartedReason(here)}
                </Explanation>
              </>
            ),
          },
        ]
      : []),
    ...(check.error
      ? [
          {
            key: "start-error",
            tone: "danger" as const,
            icon: "mdi:close-circle-outline",
            role: "alert" as const,
            text: `Could not start the check: ${check.error.message}`,
          },
        ]
      : []),
  ];

  return (
    <MergeOverview
      branchName={branchName}
      result={result}
      loadingSteps={isLoadingSteps}
      mainBranchName={main}
      here={here}
      verdict={
        <MergeVerdict
          tone={tone}
          icon={icon}
          isBusy={isChecking || isReadingVerdict}
          title={
            isReadingVerdict
              ? "Reading the remaining merge check results…"
              : unconfirmed
                ? `The last check passed, but the staged schema on ${branchName} could not be verified`
                : getMergeCheckTitle(displayState, result, main)
          }
          reason={reason}
          aside={
            <>
              {result && <MergeCheckTime result={result} />}
              {merge.canStartCheck && (
                <>
                  <CheckMergeButton
                    result={result}
                    isPending={check.isPending}
                    onPress={check.start}
                  />
                  {rebaseAction}
                </>
              )}
            </>
          }
        />
      }
      notices={notices}
    >
      {error && (
        <SchemaChangeLoadFailed
          message={`Could not refresh the check of the merge into ${main}: ${error.message}`}
          onRetry={refetch}
        />
      )}
      {result && isDone && (
        <>
          {nextStepsError && (
            <RetryNotice
              message={`Could not load every schema change of the check: ${nextStepsError.error.message}`}
              isRetrying={nextStepsError.isRetrying}
              onRetry={nextStepsError.retry}
              label="Try again"
              className="border-t-0 px-0"
            />
          )}
          <DataValidationsOnMain
            result={result}
            branchName={branchName}
            mainBranchName={main}
            here={here}
            nextPagesError={nextDataValidationsError}
          />
        </>
      )}
      {attempt}
    </MergeOverview>
  );
}
