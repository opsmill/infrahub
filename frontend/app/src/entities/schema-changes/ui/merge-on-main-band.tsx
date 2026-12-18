import { Spinner } from "@infrahub/ui";
import React from "react";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { RetryNotice } from "@/shared/components/errors/retry-notice";
import { Link } from "@/shared/components/ui/link";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import type {
  BeforeMergeResult,
  BeforeMergeStep,
} from "@/entities/schema-changes/domain/model/before-merge-result";
import {
  countMergeOutcomes,
  type MergeOutcomeCount,
} from "@/entities/schema-changes/domain/rules/before-merge-outcomes";
import {
  findListedRevision,
  getMergeCheckState,
  getMergeStops,
  type MergeStop,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { isCheckedAfterAttempt } from "@/entities/schema-changes/domain/rules/merge-application";
import { getMergeAttemptEnding } from "@/entities/schema-changes/ui/attempt.view";
import {
  CheckMergeButton,
  CheckMergeStartError,
} from "@/entities/schema-changes/ui/check-merge-button";
import { DataValidationsOnMain } from "@/entities/schema-changes/ui/data-validations-on-main";
import { useMergeIntoMain } from "@/entities/schema-changes/ui/hooks/use-merge-into-main";
import { useRefreshUntilStarted } from "@/entities/schema-changes/ui/hooks/use-refresh-until-started";
import { useSchemaChangeLink } from "@/entities/schema-changes/ui/hooks/use-schema-change-link";
import { useSelectedSchemaChangeId } from "@/entities/schema-changes/ui/hooks/use-selected-schema-change-id";
import {
  CalculationStage,
  CalculationTaskLink,
} from "@/entities/schema-changes/ui/impact-calculation";
import { MainChangesOnBranch } from "@/entities/schema-changes/ui/main-changes-on-branch";
import { BandMergeAttempt } from "@/entities/schema-changes/ui/merge-attempt";
import {
  MergeOutcomeBar,
  MergeOutcomeBarChecking,
} from "@/entities/schema-changes/ui/merge-outcome-bar";
import { useOperationTarget } from "@/entities/schema-changes/ui/operation-target";
import { useCalculateBeforeMergeResult } from "@/entities/schema-changes/ui/queries/calculate-before-merge-result.mutation";
import { useGetBeforeMergeResult } from "@/entities/schema-changes/ui/queries/get-before-merge-result.query";
import { useGetMergeApplication } from "@/entities/schema-changes/ui/queries/get-merge-application.query";
import { useGetSchemaChangeOperationCounts } from "@/entities/schema-changes/ui/queries/get-schema-change-operation-counts.query";
import { useGetSchemaChangeToMergeCount } from "@/entities/schema-changes/ui/queries/get-schema-changes-to-merge.query";
import { useGetStagedSchemaChange } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import { schemaChangesQueryKeys } from "@/entities/schema-changes/ui/queries/schema-change.query-keys";
import {
  BEFORE_MERGE_RESULT_POLL_INTERVAL_MS,
  BEFORE_MERGE_RESULT_START_TIMEOUT_MS,
} from "@/entities/schema-changes/ui/queries/schema-changes.constants";
import {
  getCheckNotStartedText,
  getMergeCheckTitle,
  getMergeStopPlace,
  getMergeStopVersion,
  getNotCheckedAfterText,
  getOutOfDateText,
  MERGE_CHECK_LOOK,
  OUT_OF_DATE_LOOK,
} from "@/entities/schema-changes/ui/result-on-main.view";
import { STATUS_TONE_TEXT } from "@/entities/schema-changes/ui/schema-change.view";
import {
  useLoadedSchemaChanges,
  useSchemaChangeHistory,
} from "@/entities/schema-changes/ui/schema-change-history";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";

interface MergeStopTextProps {
  stop: MergeStop;
  branchName: string;
  mainBranchName: string;
  /** Whether the merge also stops at a schema change of the default branch, which the band names first. */
  isAfterMainStop: boolean;
}

/** The place where the merge would stop, out of the applied schema changes of the branch as the history counts them. */
function MergeStopPlace({ stop, branchName }: { stop: MergeStop; branchName: string }) {
  const { data: count } = useGetSchemaChangeToMergeCount({ branchName });
  return getMergeStopPlace(stop, count ?? stop.total);
}

/** The version of a schema change of the default branch where the merge would stop, linked to its page. */
function MainStopVersion({ stop, version }: { stop: MergeStop; version: string }) {
  const change = stop.step.schema_change;
  const href = useSchemaChangeLink(change?.id ?? "", change?.branch ?? "");
  return (
    <Link to={href} className="font-mono">
      {version}
    </Link>
  );
}

/** Where the merge would stop, with the version of that schema change selecting it when the history lists it. */
function MergeStopText({ stop, branchName, mainBranchName, isAfterMainStop }: MergeStopTextProps) {
  const [, setSelectedId] = useSelectedSchemaChangeId();
  const changes = useLoadedSchemaChanges();
  const listed = findListedRevision(stop.step, changes);
  const version = getMergeStopVersion(stop);
  const notChecked = getNotCheckedAfterText(stop);

  if (stop.side === "MAIN") {
    return (
      <>
        {` · stops at ${mainBranchName}'s schema change `}
        {version && <MainStopVersion stop={stop} version={version} />}
        {version && ", "}
        {getMergeStopPlace(stop, stop.total)}
        {notChecked && `; ${notChecked}`}
      </>
    );
  }

  return (
    <>
      {isAfterMainStop ? ` · and at ${branchName}'s schema change ` : " · stops at "}
      {version &&
        (listed ? (
          <button
            type="button"
            onClick={() => setSelectedId(listed.id)}
            className={classNames(focusVisibleStyle, "rounded-sm font-mono underline")}
          >
            {version}
          </button>
        ) : (
          <span className="font-mono">{version}</span>
        ))}
      {version && ", "}
      <MergeStopPlace stop={stop} branchName={branchName} />
      {notChecked && `; ${notChecked}`}
    </>
  );
}

interface OutcomesProps {
  result: BeforeMergeResult;
  branchName: string;
  mainBranchName: string;
}

/** The operations of the merge by their outcome on the default branch, each section leading to its first operation. */
function MergeOutcomes({ result, branchName, mainBranchName }: OutcomesProps) {
  const [, setSelectedId] = useSelectedSchemaChangeId();
  const { setTarget } = useOperationTarget();
  const changes = useLoadedSchemaChanges();
  const schemaChangeIds = result.steps.items.flatMap(({ schema_change: change }) =>
    change?.branch === branchName ? [change.id] : []
  );
  const operationCounts = useGetSchemaChangeOperationCounts({ branchName, schemaChangeIds });
  // The counts wait for the operation counts, so that the sections do not change size once they arrive.
  if (operationCounts.isPending && schemaChangeIds.length > 0) {
    return <div aria-hidden="true" className="min-h-10" />;
  }

  const getRevisionId = (step: BeforeMergeStep): string | null => {
    const listed = findListedRevision(step, changes);
    if (listed) return listed.id;
    const id = step.schema_change?.id;
    return id && operationCounts.data?.has(id) ? id : null;
  };

  const outcomes = countMergeOutcomes(
    result,
    (step) =>
      (step.schema_change && operationCounts.data?.get(step.schema_change.id)) ??
      findListedRevision(step, changes)?.operation_count
  );
  if (outcomes.total === 0 && outcomes.uncountedStepCount === 0) return null;

  const select = ({ operations }: MergeOutcomeCount) => {
    for (const { step, position } of operations) {
      const schemaChangeId = getRevisionId(step);
      if (!schemaChangeId) continue;
      setTarget({ schemaChangeId, position });
      setSelectedId(schemaChangeId);
      return;
    }
  };

  return (
    <div className="flex flex-col gap-1">
      <MergeOutcomeBar counts={outcomes.counts} mainBranchName={mainBranchName} onSelect={select} />
      {outcomes.isPartial && (
        <p className="text-foreground-muted text-xs">
          Counts the operations of the first {result.steps.items.length} of the {result.steps.count}{" "}
          schema changes of the merge.
        </p>
      )}
      {outcomes.uncountedStepCount > 0 && (
        <p className="text-foreground-muted text-xs">
          Leaves out the operations of {pluralize(outcomes.uncountedStepCount, "schema change")}{" "}
          whose operations could not be read.
        </p>
      )}
    </div>
  );
}

interface MergeOnMainBandProps {
  /** The branch whose merge into the default branch the band describes. */
  branchName: string;
}

/**
 * Whether the selected entry of the history is the staged schema change, which the history lists
 * first and so selects when nothing else is selected.
 */
function useIsStagedSchemaChangeSelected(branchName: string, enabled: boolean): boolean {
  const { scope } = useSchemaChangeHistory();
  const [selectedId] = useSelectedSchemaChangeId();
  const { data: staged } = useGetStagedSchemaChange(
    { branchName },
    { enabled: enabled && scope === "BRANCH" }
  );
  return scope === "BRANCH" && !!staged && (selectedId ?? staged.id) === staged.id;
}

/**
 * What merging the branch into the default branch would do, under the header of the view: the
 * result of the last check, its time, the button that checks again, and the operations of the merge
 * by their outcome. A merge never applies the staged schema, so the button that checks again does
 * not show while the staged schema is selected.
 */
export function MergeOnMainBand({ branchName }: MergeOnMainBandProps) {
  const merge = useMergeIntoMain(branchName);
  const isOpen = merge.state === "OPEN";
  const {
    data: result,
    error,
    refetch,
    nextStepsError,
    nextDataValidationsError,
  } = useGetBeforeMergeResult({ branchName }, { enabled: isOpen });
  const calculate = useCalculateBeforeMergeResult();
  const mark = `${result?.status ?? ""} ${result?.calculated_at ?? ""}`;
  const [isNotStarted, setIsNotStarted] = React.useState(false);
  const [lastMark, setLastMark] = React.useState(mark);
  // The check that was already waiting or running has ended once the result changes to another state.
  if (mark !== lastMark) {
    setLastMark(mark);
    if (result?.status !== SchemaChangeImpactStatus.RUNNING) setIsNotStarted(false);
  }
  const { waitForStart, isWaiting: isWaitingForCheck } = useRefreshUntilStarted({
    mark,
    queryKey: schemaChangesQueryKeys.beforeMerge({ branchName }),
    intervalMs: BEFORE_MERGE_RESULT_POLL_INTERVAL_MS,
    timeoutMs: BEFORE_MERGE_RESULT_START_TIMEOUT_MS,
  });
  const { data: lastMerge } = useGetMergeApplication({ branchName }, { enabled: isOpen });
  const isStagedSelected = useIsStagedSchemaChangeSelected(branchName, isOpen);

  if (merge.state === "NONE") return null;
  const main = merge.mainBranchName;

  if (merge.state === "CLOSED") {
    return (
      <section
        aria-label={`Merge into ${main}`}
        className="flex items-center gap-1.5 px-4 pb-3 text-foreground-muted text-sm"
      >
        <Icon icon="mdi:source-merge" aria-hidden="true" className="size-4 shrink-0" />
        {merge.reason}
      </section>
    );
  }

  if (error) {
    return (
      <SchemaChangeLoadFailed
        className="px-4 pb-3"
        message={`Could not load the check of the merge into ${main}: ${error.message}`}
        onRetry={refetch}
      />
    );
  }

  if (result === undefined) {
    return (
      <div className="flex min-h-7 items-center gap-2 px-4 pb-3 text-foreground-muted text-sm">
        <Spinner aria-hidden="true" />
        Loading the check of the merge into {main}…
      </div>
    );
  }

  const state = getMergeCheckState(result);
  const stops = getMergeStops(result);
  const hasMainStop = stops.some(({ side }) => side === "MAIN");
  const { icon, tone } = MERGE_CHECK_LOOK[state];
  const isChecking = state === "CHECKING";

  return (
    <section aria-label={`Merge into ${main}`} className="flex flex-col gap-1 px-4 pb-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <div className="flex min-w-0 grow basis-72 flex-col gap-0.5 text-sm">
          <span
            className={classNames(
              "inline-flex items-start gap-1.5 font-medium",
              STATUS_TONE_TEXT[tone]
            )}
          >
            {isChecking ? (
              <Spinner aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            ) : (
              <Icon icon={icon} aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            )}
            <span>
              {getMergeCheckTitle(state, result, main)}
              <CalculationStage calculation={result} />
              {stops.map((stop) => (
                <MergeStopText
                  key={stop.side}
                  stop={stop}
                  branchName={branchName}
                  mainBranchName={main}
                  isAfterMainStop={stop.side === "BRANCH" && hasMainStop}
                />
              ))}
              {state === "PASSES" &&
                lastMerge &&
                isCheckedAfterAttempt(result?.calculated_at, lastMerge) &&
                ` · checked again after the last merge ${getMergeAttemptEnding(lastMerge.status)}`}
            </span>
          </span>
          {result?.refusals.map((refusal) => (
            <span key={refusal} className="break-words pl-5.5">
              {refusal}
            </span>
          ))}
          {state === "CHECK_FAILED" && (result?.error || result?.task_id) && (
            <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-1 pl-5.5">
              {result.error && (
                <span className="break-words text-foreground-muted">{result.error}</span>
              )}
              <CalculationTaskLink calculation={result} />
            </span>
          )}
          {state === "NOT_CHECKED" && !isStagedSelected && (
            <span className="pl-5.5 text-foreground-muted">
              Check it to view what the merge would run and validate on the data of {main}.
            </span>
          )}
          {result?.out_of_date && (
            <span
              className={classNames(
                "inline-flex items-start gap-1.5 text-xs",
                STATUS_TONE_TEXT[OUT_OF_DATE_LOOK.tone]
              )}
            >
              <Icon
                icon={OUT_OF_DATE_LOOK.icon}
                aria-hidden="true"
                className="mt-0.5 size-4 shrink-0"
              />
              {getOutOfDateText(branchName, main)}
            </span>
          )}
          {calculate.error && <CheckMergeStartError error={calculate.error} />}
          {isNotStarted && (
            <span role="status" className="break-words text-foreground-muted">
              {getCheckNotStartedText(branchName)}
            </span>
          )}
        </div>
        <div className="ml-auto inline-flex items-center gap-3">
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
          {!isStagedSelected && (
            <CheckMergeButton
              result={result}
              isPending={calculate.isPending || isWaitingForCheck}
              onPress={() => {
                setIsNotStarted(false);
                calculate.mutate(
                  { branchName },
                  {
                    onSuccess: ({ started }) => {
                      if (started) waitForStart();
                      else setIsNotStarted(true);
                    },
                  }
                );
              }}
            />
          )}
        </div>
      </div>
      {isChecking ? (
        <MergeOutcomeBarChecking />
      ) : (
        result &&
        result.status === SchemaChangeImpactStatus.DONE && (
          <>
            <MergeOutcomes result={result} branchName={branchName} mainBranchName={main} />
            {nextStepsError && (
              <RetryNotice
                message={`Could not load every schema change of the check: ${nextStepsError.error.message}`}
                isRetrying={false}
                onRetry={nextStepsError.retry}
                label="Try again"
                className="border-t-0 px-0"
              />
            )}
            <DataValidationsOnMain
              result={result}
              branchName={branchName}
              mainBranchName={main}
              nextPagesError={nextDataValidationsError}
            />
            <MainChangesOnBranch result={result} branchName={branchName} mainBranchName={main} />
          </>
        )
      )}
      <BandMergeAttempt
        branchName={branchName}
        mainBranchName={main}
        isRefusalShown={!!result?.refusals.length}
      />
    </section>
  );
}
