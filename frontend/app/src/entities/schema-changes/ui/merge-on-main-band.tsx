import { Spinner } from "@infrahub/ui";
import type React from "react";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";
import { DateDisplay } from "@/shared/components/display/date-display";
import { RetryNotice } from "@/shared/components/errors/retry-notice";

import {
  getMainChangesOnBranch,
  getMergeCheckState,
  getMergeStops,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { isCheckedAfterAttempt } from "@/entities/schema-changes/domain/rules/merge-application";
import { getMergeAttemptEnding } from "@/entities/schema-changes/ui/attempt.view";
import { CheckMergeButton } from "@/entities/schema-changes/ui/check-merge-button";
import { DataValidationsOnMain } from "@/entities/schema-changes/ui/data-validations-on-main";
import { Explanation } from "@/entities/schema-changes/ui/explanation";
import { useSelectedSchemaChangeId } from "@/entities/schema-changes/ui/hooks/use-selected-schema-change-id";
import { CalculationTaskLink } from "@/entities/schema-changes/ui/impact-calculation";
import { BandMergeAttempt } from "@/entities/schema-changes/ui/merge-attempt";
import { EmptyMergeOutcomeBar } from "@/entities/schema-changes/ui/merge-outcome-bar";
import { OutOfDateText } from "@/entities/schema-changes/ui/out-of-date-text";
import { useGetMergeApplication } from "@/entities/schema-changes/ui/queries/get-merge-application.query";
import { useGetStagedSchemaChange } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import {
  getCheckNotStartedReason,
  getMergeCheckTitle,
  MERGE_CHECK_LOOK,
  OUT_OF_DATE_LOOK,
} from "@/entities/schema-changes/ui/result-on-main.view";
import {
  useBranchReference,
  useSchemaChangeHistory,
} from "@/entities/schema-changes/ui/schema-change-history";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";

import { useStartMergeCheck } from "./hooks/use-start-merge-check";
import { MergeOutcomes } from "./merge-outcomes";
import { MergeBandNotice, type MergeNotice, MergeOverview, MergeVerdict } from "./merge-overview";
import { MergeStopsLine } from "./merge-stops-line";
import { useMergeCheck } from "./result-on-main";

interface MergeOnMainBandProps {
  /** The branch whose merge into the default branch the band describes. */
  branchName: string;
}

/**
 * What merging the branch into the default branch would do, under the header of the view: the
 * verdict of the last check with why, its time and the button that checks again; the notices; the
 * operations of the merge by their outcome; and the two steps of the merge. A merge never applies
 * the staged schema, so the button that checks again does not show while the staged schema is
 * selected.
 */
export function MergeOnMainBand({ branchName }: MergeOnMainBandProps) {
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
  const { data: lastMerge } = useGetMergeApplication({ branchName }, { enabled: isOpen });
  const { data: staged } = useGetStagedSchemaChange({ branchName }, { enabled: isOpen });
  const { scope } = useSchemaChangeHistory();
  const [selectedId, setSelectedId] = useSelectedSchemaChangeId();
  const isStagedSelected =
    scope === "BRANCH" && !!staged && (selectedId ?? staged.id) === staged.id;
  const here = useBranchReference();

  if (merge.state === "NONE") return null;
  const main = merge.mainBranchName;

  const attempt = isOpen && <BandMergeAttempt branchName={branchName} mainBranchName={main} />;
  if (merge.state === "CLOSED" || result === undefined) {
    let verdict: React.ReactNode;
    let message: string;
    let label: string;
    if (merge.state === "CLOSED") {
      verdict = <span>{merge.reason}</span>;
      message = "This branch can no longer be checked for merge.";
      label = "Branch closed";
    } else if (error) {
      verdict = (
        <SchemaChangeLoadFailed
          message={`Could not load the check of the merge into ${main}: ${error.message}`}
          onRetry={refetch}
        />
      );
      message = "Retry loading the check to see operation outcomes.";
      label = "Could not load check";
    } else {
      verdict = (
        <div className="flex items-center gap-2">
          <Spinner aria-hidden="true" />
          Loading the check of the merge into {main}…
        </div>
      );
      message = "Loading operation outcomes…";
      label = "Loading check…";
    }
    return (
      <MergeOverview
        mainBranchName={main}
        here={here}
        checkStateLabel={label}
        verdict={verdict}
        outcomes={<EmptyMergeOutcomeBar message={message} />}
      >
        {attempt}
      </MergeOverview>
    );
  }

  const state = getMergeCheckState(result);
  const stops = getMergeStops(result);
  const isReadingVerdict =
    state === "PARTLY_READ" &&
    (isLoadingSteps || isLoadingValidations) &&
    !nextStepsError &&
    !nextDataValidationsError;
  const { icon, tone } = MERGE_CHECK_LOOK[isReadingVerdict ? "CHECKING" : state];
  const isChecking = state === "CHECKING";
  const isDone = result?.status === SchemaChangeImpactStatus.DONE;
  const mainSteps = result ? getMainChangesOnBranch(result).steps : [];
  const firstMainChangeId = mainSteps.find((step) => step.schema_change)?.schema_change?.id;
  const areStepsShown = isDone && mainSteps.length > 0;

  const showCheckButton = merge.canStartCheck && !isStagedSelected;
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
    showCheckButton &&
    `Check it to view what the merge would run and validate on the data of ${main}.`
  ) : (
    state === "PASSES" &&
    lastMerge &&
    isCheckedAfterAttempt(result?.calculated_at, lastMerge) &&
    `Checked again after the last merge ${getMergeAttemptEnding(lastMerge.status)}.`
  );

  const refusals = result?.refusals ?? [];
  const notices: MergeNotice[] = [
    ...refusals.map((refusal) => ({
      key: refusal,
      tone: "danger" as const,
      icon: "mdi:close-octagon-outline",
      text: refusal,
    })),
    // A refusal of the API already says that a schema is staged.
    ...(staged && refusals.length === 0
      ? [
          {
            key: "staged",
            tone: "info" as const,
            icon: "mdi:lock-outline",
            text: "A schema is staged. Apply or discard it to merge.",
          },
        ]
      : []),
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
      result={result}
      loadingSteps={isLoadingSteps}
      mainBranchName={main}
      here={here}
      onViewMainChanges={firstMainChangeId ? () => setSelectedId(firstMainChangeId) : undefined}
      verdict={
        <MergeVerdict
          tone={tone}
          icon={icon}
          isBusy={isChecking || isReadingVerdict}
          title={
            isReadingVerdict
              ? "Reading the remaining merge check results…"
              : getMergeCheckTitle(state, result, main)
          }
          reason={reason}
          aside={
            <>
              {result && (
                <span className="inline-flex items-center gap-1 text-foreground-muted text-xs">
                  {isChecking ? "Started" : "Checked"}
                  <DateDisplay
                    date={result.calculated_at}
                    fullTimestamp
                    containerClassName="inline-flex"
                    className="tabular-nums"
                  />
                </span>
              )}
              {showCheckButton && (
                <CheckMergeButton
                  result={result}
                  isPending={check.isPending}
                  onPress={check.start}
                />
              )}
            </>
          }
        />
      }
      notices={
        notices.length > 0 && (
          <ul aria-label="Notices" className="flex flex-col gap-1.5">
            {notices.map(({ key, ...notice }) => (
              <MergeBandNotice key={key} {...notice} />
            ))}
          </ul>
        )
      }
      outcomes={
        result && isDone ? (
          <MergeOutcomes
            loadingSteps={isLoadingSteps}
            result={result}
            branchName={branchName}
            mainBranchName={main}
          />
        ) : (
          <EmptyMergeOutcomeBar
            message={
              isChecking
                ? "Operation counts appear when the check finishes."
                : result
                  ? "The check failed. A completed check shows the operations grouped by outcome."
                  : !merge.canStartCheck
                    ? "This branch cannot start a merge check in its current state."
                    : "Check the merge to see how the branch’s schema operations would affect data."
            }
          />
        )
      }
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
