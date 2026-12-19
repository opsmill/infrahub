import { Spinner } from "@infrahub/ui";
import React from "react";

import { SchemaChangeImpactStatus } from "@/shared/api/graphql/generated/types";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { RetryNotice } from "@/shared/components/errors/retry-notice";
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
  getMainChangesOnBranch,
  getMergeCheckState,
  getMergeStops,
  getStepSide,
  isStepChecked,
  type MergeStop,
} from "@/entities/schema-changes/domain/rules/before-merge-result";
import { isCheckedAfterAttempt } from "@/entities/schema-changes/domain/rules/merge-application";
import { getMergeAttemptEnding } from "@/entities/schema-changes/ui/attempt.view";
import { CheckMergeButton } from "@/entities/schema-changes/ui/check-merge-button";
import { DataValidationsOnMain } from "@/entities/schema-changes/ui/data-validations-on-main";
import { Explanation } from "@/entities/schema-changes/ui/explanation";
import { useMergeIntoMain } from "@/entities/schema-changes/ui/hooks/use-merge-into-main";
import { useRefreshUntilStarted } from "@/entities/schema-changes/ui/hooks/use-refresh-until-started";
import { useSelectedSchemaChangeId } from "@/entities/schema-changes/ui/hooks/use-selected-schema-change-id";
import { CalculationTaskLink } from "@/entities/schema-changes/ui/impact-calculation";
import { BandMergeAttempt } from "@/entities/schema-changes/ui/merge-attempt";
import {
  EmptyMergeOutcomeBar,
  MergeOutcomeBar,
} from "@/entities/schema-changes/ui/merge-outcome-bar";
import { MergeSteps } from "@/entities/schema-changes/ui/merge-steps";
import { useOperationTarget } from "@/entities/schema-changes/ui/operation-target";
import { OutOfDateText } from "@/entities/schema-changes/ui/out-of-date-text";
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
  getCheckNotStartedReason,
  getMergeCheckTitle,
  getMergeStopPlace,
  getMergeStopVersion,
  getNotCheckedAfterText,
  MERGE_CHECK_LOOK,
  OUT_OF_DATE_LOOK,
} from "@/entities/schema-changes/ui/result-on-main.view";
import { STATUS_TONE_TEXT, type StatusTone } from "@/entities/schema-changes/ui/schema-change.view";
import {
  useBranchReference,
  useLoadedSchemaChanges,
  useSchemaChangeHistory,
} from "@/entities/schema-changes/ui/schema-change-history";
import { SchemaChangeLoadFailed } from "@/entities/schema-changes/ui/schema-change-load-failed";
import { Count } from "@/entities/schema-changes/ui/schema-change-summary-parts";

/** The place where the merge would stop, out of the applied schema changes of the branch as the history counts them. */
function BranchStopPlace({ stop, branchName }: { stop: MergeStop; branchName: string }) {
  const { data: count } = useGetSchemaChangeToMergeCount({ branchName });
  return getMergeStopPlace(stop, count ?? stop.total);
}

const VERSION_BUTTON = classNames(
  focusVisibleStyle,
  "rounded-sm font-mono text-foreground underline decoration-dotted underline-offset-2 hover:decoration-solid"
);

interface StopsLineProps {
  stops: MergeStop[];
  branchName: string;
  mainBranchName: string;
  here: string;
  /** Whether the line counts the schema changes left unchecked, which the steps of the merge count when they show. */
  isUncheckedCounted: boolean;
}

/**
 * "Stops at main's 00026 (2 of 3) and this branch's 00029 (5 of 6).", each version selecting its
 * schema change in the history when the history lists it.
 */
function StopsLine({
  stops,
  branchName,
  mainBranchName,
  here,
  isUncheckedCounted,
}: StopsLineProps) {
  const [, setSelectedId] = useSelectedSchemaChangeId();
  const changes = useLoadedSchemaChanges();
  const hasMainStop = stops.some(({ side }) => side === "MAIN");
  const notChecked = stops.length === 1 && stops[0] ? getNotCheckedAfterText(stops[0]) : null;
  const unchecked = stops.reduce((total, stop) => total + stop.notCheckedAfter, 0);

  return (
    <>
      {stops.map((stop, index) => {
        const version = getMergeStopVersion(stop);
        const selectableId =
          stop.side === "MAIN"
            ? stop.step.schema_change?.id
            : findListedRevision(stop.step, changes)?.id;
        const whose =
          stop.side === "MAIN" ? `${mainBranchName}'s ` : hasMainStop ? `${here}'s ` : "";
        return (
          <span key={stop.side}>
            {index === 0 ? "Stops at " : " and "}
            {whose}
            {version &&
              (selectableId ? (
                <button
                  type="button"
                  onClick={() => setSelectedId(selectableId)}
                  className={VERSION_BUTTON}
                >
                  {version}
                </button>
              ) : (
                <span className="font-mono">{version}</span>
              ))}
            <span className="tabular-nums">
              {version ? " (" : ""}
              {stop.side === "BRANCH" ? (
                <BranchStopPlace stop={stop} branchName={branchName} />
              ) : (
                getMergeStopPlace(stop, stop.total)
              )}
              {version ? ")" : ""}
            </span>
          </span>
        );
      })}
      .
      {isUncheckedCounted && unchecked > 0 && (
        <span className="tabular-nums">
          {" "}
          {notChecked
            ? `${notChecked.charAt(0).toUpperCase()}${notChecked.slice(1)}.`
            : `${pluralize(unchecked, "schema change")} after them ${unchecked === 1 ? "isn't" : "aren't"} checked.`}
        </span>
      )}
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
    return <EmptyMergeOutcomeBar message="Loading operation counts…" />;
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
  if (outcomes.total === 0) {
    if (outcomes.isPartial || outcomes.uncountedStepCount > 0) {
      return (
        <EmptyMergeOutcomeBar message="Could not load all branch operations for this check." />
      );
    }
    if (result.out_of_date)
      return (
        <EmptyMergeOutcomeBar message="The last check is out of date. Current merge outcomes have not been calculated." />
      );
    if (result.refusals.length > 0)
      return (
        <EmptyMergeOutcomeBar message="The merge was refused before any branch operations were counted." />
      );
    return (
      <EmptyMergeOutcomeBar
        message={`The last check found no branch schema operations to apply to ${mainBranchName}.`}
      />
    );
  }

  const select = ({ operations }: MergeOutcomeCount) => {
    for (const { step, position } of operations) {
      const schemaChangeId = getRevisionId(step);
      if (!schemaChangeId) continue;
      setTarget({ schemaChangeId, position });
      setSelectedId(schemaChangeId);
      return;
    }
  };

  const migrationCount = result.steps.items
    .filter((step) => getStepSide(step) === "BRANCH" && isStepChecked(step))
    .reduce((total, step) => total + step.migrations.count, 0);

  return (
    <div className="flex flex-col gap-1.5">
      <p className="text-foreground-muted text-sm">
        <Count count={outcomes.total} word="operation" />
        {" · "}
        <Count count={migrationCount} word="migration" />
      </p>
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

function OutcomeSummary({ main, children }: { main: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-1">
      <h3 className="font-medium text-sm">Branch schema operations by outcome on {main}</h3>
      {children}
    </section>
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

const VERDICT_SURFACE: Record<StatusTone, string> = {
  success: "bg-success-surface text-success",
  danger: "bg-danger-surface text-danger",
  warning: "bg-warning-surface text-warning",
  info: "bg-info-surface text-info",
  muted: "bg-content-strong text-foreground-muted",
};

// The darker warning token keeps the title at 4.5:1 on the page in both themes.
const VERDICT_TEXT: Record<StatusTone, string> = { ...STATUS_TONE_TEXT, warning: "text-warning" };

const NOTICE_ICON: Record<StatusTone, string> = { ...STATUS_TONE_TEXT, warning: "text-warning" };

interface VerdictProps {
  tone: StatusTone;
  icon: string;
  isBusy: boolean;
  title: string;
  reason: React.ReactNode;
  aside: React.ReactNode;
}

/** The verdict of the band: its icon on a tinted disc, the title in its tone, one line on why, and the actions. */
function Verdict({ tone, icon, isBusy, title, reason, aside }: VerdictProps) {
  return (
    <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
      <div className="flex min-w-0 grow basis-80 items-start gap-3">
        <span
          aria-hidden="true"
          className={classNames(
            "flex size-8 shrink-0 items-center justify-center rounded-full",
            VERDICT_SURFACE[tone]
          )}
        >
          {isBusy ? <Spinner className="size-4" /> : <Icon icon={icon} className="size-5" />}
        </span>
        <div className={classNames("flex min-w-0 flex-col gap-0.5", !reason && "pt-1")}>
          <p
            className={classNames(
              "text-balance font-semibold text-base leading-6",
              VERDICT_TEXT[tone]
            )}
          >
            {title}
          </p>
          {reason && <div className="text-pretty text-foreground-muted text-sm">{reason}</div>}
        </div>
      </div>
      <div className="ml-auto flex items-center gap-3 pt-1">{aside}</div>
    </div>
  );
}

interface Notice {
  key: string;
  tone: StatusTone;
  icon: string;
  text: React.ReactNode;
  role?: "status" | "alert";
}

/** One look for every notice of the band: a quiet surface with no border, its tone on the icon only. */
function BandNotice({ tone, icon, text, role }: Omit<Notice, "key">) {
  return (
    <li
      role={role}
      className="flex w-fit max-w-full items-start gap-2 rounded-md bg-content-muted px-3 py-1.5 text-sm"
    >
      <Icon
        icon={icon}
        aria-hidden="true"
        className={classNames("mt-0.5 size-4 shrink-0", NOTICE_ICON[tone])}
      />
      <span className="min-w-0 max-w-prose text-pretty break-words">{text}</span>
    </li>
  );
}

/**
 * What merging the branch into the default branch would do, under the header of the view: the
 * verdict of the last check with why, its time and the button that checks again; the notices; the
 * operations of the merge by their outcome; and the two steps of the merge. A merge never applies
 * the staged schema, so the button that checks again does not show while the staged schema is
 * selected.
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
  const { data: staged } = useGetStagedSchemaChange({ branchName }, { enabled: isOpen });
  const isStagedSelected = useIsStagedSchemaChangeSelected(branchName, isOpen);
  const [, setSelectedId] = useSelectedSchemaChangeId();
  const here = useBranchReference();

  if (merge.state === "NONE") return null;
  const main = merge.mainBranchName;

  if (merge.state === "CLOSED") {
    return (
      <section aria-label={`Merge into ${main}`} className="flex flex-col gap-2 px-4 pb-3 text-sm">
        <span>{merge.reason}</span>
        <OutcomeSummary main={main}>
          <EmptyMergeOutcomeBar message="This branch can no longer be checked for merge." />
        </OutcomeSummary>
        <MergeSteps mainBranchName={main} here={here} checkStateLabel="Branch closed" />
      </section>
    );
  }

  const attempt = <BandMergeAttempt branchName={branchName} mainBranchName={main} />;
  if (error) {
    return (
      <div className="space-y-2 px-4 pb-3">
        <SchemaChangeLoadFailed
          message={`Could not load the check of the merge into ${main}: ${error.message}`}
          onRetry={refetch}
        />
        <OutcomeSummary main={main}>
          <EmptyMergeOutcomeBar message="Retry loading the check to see operation outcomes." />
        </OutcomeSummary>
        <MergeSteps mainBranchName={main} here={here} checkStateLabel="Could not load check" />
        {attempt}
      </div>
    );
  }

  if (result === undefined) {
    return (
      <div className="space-y-2 px-4 pb-3 text-sm">
        <div className="flex items-center gap-2">
          <Spinner aria-hidden="true" />
          Loading the check of the merge into {main}…
        </div>
        <OutcomeSummary main={main}>
          <EmptyMergeOutcomeBar message="Loading operation outcomes…" />
        </OutcomeSummary>
        <MergeSteps mainBranchName={main} here={here} checkStateLabel="Loading check…" />
        {attempt}
      </div>
    );
  }

  const state = getMergeCheckState(result);
  const stops = getMergeStops(result);
  const { icon, tone } = MERGE_CHECK_LOOK[state];
  const isChecking = state === "CHECKING";
  const isDone = result?.status === SchemaChangeImpactStatus.DONE;
  const mainSteps = result ? getMainChangesOnBranch(result).steps : [];
  const firstMainChangeId = mainSteps.find((step) => step.schema_change)?.schema_change?.id;
  const areStepsShown = isDone && mainSteps.length > 0;

  const reason = isChecking ? (
    result?.stage
  ) : stops.length > 0 ? (
    <StopsLine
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
    !isStagedSelected &&
    `Check it to view what the merge would run and validate on the data of ${main}.`
  ) : (
    state === "PASSES" &&
    lastMerge &&
    isCheckedAfterAttempt(result?.calculated_at, lastMerge) &&
    `Checked again after the last merge ${getMergeAttemptEnding(lastMerge.status)}.`
  );

  const refusals = result?.refusals ?? [];
  const notices: Notice[] = [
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
    ...(isNotStarted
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
    ...(calculate.error
      ? [
          {
            key: "start-error",
            tone: "danger" as const,
            icon: "mdi:close-circle-outline",
            role: "alert" as const,
            text: `Could not start the check: ${calculate.error.message}`,
          },
        ]
      : []),
  ];

  return (
    <section aria-label={`Merge into ${main}`} className="flex flex-col gap-3 px-4 pb-4">
      <Verdict
        tone={tone}
        icon={icon}
        isBusy={isChecking}
        title={getMergeCheckTitle(state, result, main)}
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
          </>
        }
      />
      <div
        className={classNames(
          "grid min-w-0 items-start gap-3",
          notices.length > 0 && "lg:grid-cols-2 lg:gap-8"
        )}
      >
        {notices.length > 0 && (
          <ul aria-label="Notices" className="flex flex-col gap-1.5">
            {notices.map(({ key, ...notice }) => (
              <BandNotice key={key} {...notice} />
            ))}
          </ul>
        )}
        <OutcomeSummary main={main}>
          {result && isDone ? (
            <MergeOutcomes result={result} branchName={branchName} mainBranchName={main} />
          ) : (
            <EmptyMergeOutcomeBar
              message={
                isChecking
                  ? "Operation counts appear when the check finishes."
                  : result
                    ? "The check failed. A completed check shows the operations grouped by outcome."
                    : "Check the merge to see how the branch’s schema operations would affect data."
              }
            />
          )}
        </OutcomeSummary>
      </div>
      <MergeSteps
        result={result}
        mainBranchName={main}
        here={here}
        onViewMainChanges={firstMainChangeId ? () => setSelectedId(firstMainChangeId) : undefined}
      />
      {result && isDone && (
        <>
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
            here={here}
            nextPagesError={nextDataValidationsError}
          />
        </>
      )}
      {attempt}
    </section>
  );
}
